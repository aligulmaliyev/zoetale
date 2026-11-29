"""M50: sends the email queue (`email_messages`), next to the job runner.

Every few seconds it takes the due rows one by one (`FOR UPDATE SKIP LOCKED`, so two
workers never take the same one), decides in that short transaction whether each may go
(`email_service.prepare`), commits it as `sending`, and only then calls the provider, with
no row locked. The provider gets the message's id as its idempotency key, so a row sent
twice (a crash after the call, recovered 10 minutes later) is one email. Every minute it
also queues the team's daily summary and alerts while `EMAIL_ENABLED=true`.
"""

import asyncio
import logging
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.enums import EmailStatus
from app.email.addresses import mask_email
from app.email.dispatcher import EmailDispatcher
from app.errors import EmailAlreadySent, ProviderError
from app.providers.base import OutgoingEmail, RunpodBalanceReader
from app.services import admin_email_digest, email_service
from app.services.state_machine import set_email_status

logger = logging.getLogger(__name__)

EMAIL_POLL_INTERVAL_SECONDS = 5.0
TEAM_MAIL_INTERVAL_SECONDS = 60.0
# The provider id recorded when the provider says an earlier attempt already sent it.
ALREADY_SENT_ID = "already_sent"


class EmailWorker:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        dispatcher: EmailDispatcher,
        settings: Settings,
        *,
        balance_reader: RunpodBalanceReader | None = None,
        interval_seconds: float = EMAIL_POLL_INTERVAL_SECONDS,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._dispatcher = dispatcher
        self._settings = settings
        self._balances = admin_email_digest.RunpodBalanceCache(balance_reader)
        self._interval_seconds = interval_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._team_mail_at = 0.0

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="email-worker")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("Email sweep failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._interval_seconds)

    async def run_once(self, now: datetime | None = None) -> int:
        """Recover stuck rows, queue team mail when due, and send everything due; returns
        how many rows were handled."""
        moment = now or datetime.now(UTC)
        async with self._sessionmaker() as session:
            await email_service.recover_stuck(session, moment)
            await session.commit()
        if self._settings.email_enabled and (
            now is not None or time.monotonic() - self._team_mail_at >= TEAM_MAIL_INTERVAL_SECONDS
        ):
            self._team_mail_at = time.monotonic()
            await self.queue_team_mail(moment)
        handled = 0
        while not self._stop.is_set():
            if not await self.send_next(now or datetime.now(UTC)):
                break
            handled += 1
        return handled

    async def queue_team_mail(self, now: datetime) -> None:
        try:
            async with self._sessionmaker() as session:
                await admin_email_digest.queue_digest(session, self._settings, now, self._balances)
                await admin_email_digest.queue_alerts(session, self._settings, now, self._balances)
                await session.commit()
        except Exception:
            logger.exception("Could not queue the team's email")

    async def send_next(self, now: datetime) -> bool:
        """Take one due row and see it through; False when nothing is due."""
        async with self._sessionmaker() as session:
            message = await email_service.take_next(session, now)
            if message is None:
                return False
            message_id, kind, to_address = message.id, message.kind, message.to_address
            try:
                prepared = await email_service.prepare(session, message, self._settings, now)
            except Exception:
                # A row that cannot be built never blocks the queue.
                logger.exception("Could not build email %s", message_id)
                prepared = email_service.Skip(EmailStatus.skipped, "Could not build the email.")
            if isinstance(prepared, email_service.Skip):
                set_email_status(message, prepared.status)
                message.error = prepared.reason
                await session.commit()
                logger.info(
                    "Email %s (%s) %s: %s", message_id, kind, prepared.status, prepared.reason
                )
                return True
            set_email_status(message, EmailStatus.sending)
            message.subject = prepared.rendered.subject
            message.attempts += 1
            message.claimed_at = now
            await session.commit()
        await self._deliver(message_id, prepared.email, kind=kind.value, to_address=to_address)
        return True

    async def _deliver(
        self, message_id: uuid.UUID, email: OutgoingEmail, *, kind: str, to_address: str
    ) -> None:
        try:
            provider_id = await self._dispatcher.send(email)
        except EmailAlreadySent:
            provider_id = ALREADY_SENT_ID
        except ProviderError as error:
            await self._finish(message_id, error=error.message)
            logger.warning(
                "Email %s (%s) to %s failed: %s",
                message_id,
                kind,
                mask_email(to_address),
                email_service.clean_error(error.message),
            )
            return
        except Exception as error:
            await self._finish(message_id, error=f"Unexpected error ({type(error).__name__}).")
            logger.exception("Email %s (%s) failed unexpectedly", message_id, kind)
            return
        await self._finish(message_id, provider_id=provider_id)
        logger.info(
            "Email %s (%s) sent to %s with %s",
            message_id,
            kind,
            mask_email(to_address),
            self._dispatcher.name,
        )

    async def _finish(
        self, message_id: uuid.UUID, *, provider_id: str | None = None, error: str | None = None
    ) -> None:
        """Record the outcome; a row left `sending` (the database unreachable) is queued
        again after 10 minutes and sent with the same idempotency key."""
        try:
            async with self._sessionmaker() as session:
                moment = datetime.now(UTC)
                if provider_id is not None:
                    await email_service.mark_sent(session, message_id, provider_id, moment)
                else:
                    await email_service.mark_failed(session, message_id, error or "")
                await session.commit()
        except Exception:
            logger.exception("Could not record the outcome of email %s", message_id)
