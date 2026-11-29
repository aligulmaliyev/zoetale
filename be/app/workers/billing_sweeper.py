"""M42: next to the job runner, every minute: settles the credits of finished jobs the
runner did not settle (a crash, a cancelled job, crash recovery), and moves past-due
subscriptions past their grace period to the Free plan. M51: also gives live early-user
gifts to their early users (`gifts.grant_gift_to_early_users`). Also grants yearly
subscriptions their monthly credits on the same day of every month of their period
(`billing_service.grant_yearly_months`). Not a job."""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services import credits, gifts
from app.services.billing_service import demote_expired_grace, grant_yearly_months

logger = logging.getLogger(__name__)

BILLING_SWEEP_INTERVAL_SECONDS = 60.0


async def settle_jobs(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    """Settle every finished, unsettled job (one transaction each); returns how many."""
    async with sessionmaker() as session:
        job_ids = await credits.unsettled_job_ids(session)
    settled = 0
    for job_id in job_ids:
        try:
            async with sessionmaker() as session:
                if await credits.settle_job(session, job_id, credits.current_pricing()):
                    settled += 1
                await session.commit()
        except Exception:
            logger.exception("Could not settle the credits of job %s", job_id)
    return settled


class BillingSweeper:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        grace_days: int,
        interval_seconds: float = BILLING_SWEEP_INTERVAL_SECONDS,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._grace_days = grace_days
        self._interval_seconds = interval_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="billing-sweeper")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def sweep_once(self) -> None:
        await settle_jobs(self._sessionmaker)
        async with self._sessionmaker() as session:
            await demote_expired_grace(session, now=datetime.now(UTC), grace_days=self._grace_days)
            await session.commit()
        await grant_yearly_months(self._sessionmaker)
        await gifts.grant_gift_to_early_users(self._sessionmaker)

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.sweep_once()
            except Exception:
                logger.exception("Billing sweep failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._interval_seconds)
