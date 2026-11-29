"""M50: product emails, the high-risk rules only (`plans/milestones/M50/M50-emails.md`
"Tests"): one moment is one email, unsubscribe links and the webhook prove who they are, an
email never carries another user's data, and Resend's secrets never leave."""

import asyncio
import base64
import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_object_storage
from app.config import Settings, get_settings
from app.db.enums import (
    BillingProviderName,
    ContentStatus,
    CreditBucket,
    CreditEntryKind,
    EmailCategory,
    EmailKind,
    EmailStatus,
    TransactionKind,
    TransactionStatus,
    UserRole,
    UserStatus,
)
from app.db.models.asset import RenderAsset
from app.db.models.billing import BillingTransaction, CreditEntry
from app.db.models.email import EmailMessage, EmailSuppression
from app.db.models.user import User
from app.db.session import get_session
from app.email.badges import category_of
from app.email.dispatcher import EmailDispatcher
from app.email.tokens import make_token, token_key
from app.main import create_app
from app.services import email_service
from app.workers.email_worker import ALREADY_SENT_ID, EmailWorker
from tests.factories import make_project
from tests.fakes.resend_http import TEST_RESEND_KEY, ResendHttpStub
from tests.integration.test_key_exposure import capturing_logs

SESSION_SECRET = "email-tests-session-secret-0123456789abcdef"  # noqa: S105 (a test value)
WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"email-tests-webhook-signing-key").decode()
ADMIN = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"


def _settings(**changes: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "development",
        "dev_login_enabled": True,
        "initial_admin_email": "owner@example.com",
        "allowed_emails": [ADMIN],
        "public_base_url": "http://app.test",
        "admin_public_base_url": ADMIN_ORIGIN,
        "session_secret": SecretStr(SESSION_SECRET),
        "email_enabled": True,
        "email_activity_enabled": True,
        "email_provider": "placeholder",
        "resend_api_key": SecretStr(""),
        "resend_webhook_secret": SecretStr(WEBHOOK_SECRET),
        "admin_alert_emails": [],
        "backup_status_path": "",
    }
    return get_settings().model_copy(update={**defaults, **changes})


def _client(db_session: AsyncSession, settings: Settings) -> AsyncClient:
    app = create_app(settings)

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_object_storage] = lambda: None
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1")


def _user(email: str, name: str, **changes: Any) -> User:
    return User(
        email=email,
        display_name=name,
        role=UserRole.user,
        status=UserStatus.active,
        acknowledgements=[],
        **changes,
    )


async def _no_sleep(_seconds: float) -> None:
    return None


def _dispatcher(stub: ResendHttpStub) -> EmailDispatcher:
    return EmailDispatcher(stub.sender(), rate_per_second=10, sleep=_no_sleep)


def _signed(secret: str, body: bytes, *, at: datetime, message_id: str = "msg_1") -> dict[str, str]:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    timestamp = str(int(at.timestamp()))
    signed = f"{message_id}.{timestamp}.".encode() + body
    signature = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {
        "svix-id": message_id,
        "svix-timestamp": timestamp,
        "svix-signature": f"v1,{signature}",
        "content-type": "application/json",
    }


# --- One moment, one email -----------------------------------------------------------------


async def test_the_same_moment_queued_twice_at_once_is_sent_once(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with committed_sessionmaker() as session:
        user = _user(f"race-{uuid.uuid4().hex[:8]}@example.com", "Aysel Race")
        session.add(user)
        await session.commit()
    assert user.email is not None
    try:

        async def queue() -> uuid.UUID | None:
            async with committed_sessionmaker() as session:
                queued = await email_service.queue_email(
                    session,
                    kind=EmailKind.welcome,
                    to_address=user.email or "",
                    dedupe_key=f"welcome:{user.id}",
                    user_id=user.id,
                )
                # Hold the transaction open: the other insert waits on the unique key.
                await asyncio.sleep(0.1)
                await session.commit()
                return queued

        queued = await asyncio.gather(queue(), queue())
        assert sum(message_id is not None for message_id in queued) == 1

        stub = ResendHttpStub()
        settings = _settings(email_provider="resend")
        workers = [
            EmailWorker(committed_sessionmaker, _dispatcher(stub), settings) for _ in range(2)
        ]
        now = datetime.now(UTC)
        taken = await asyncio.gather(*(worker.send_next(now) for worker in workers))
        assert sorted(taken) == [False, True]
        assert not await workers[0].send_next(now)
        assert len(stub.requests) == 1 and len(stub.delivered) == 1
        (message_id,) = [message_id for message_id in queued if message_id is not None]
        assert stub.requests[0].headers["Idempotency-Key"] == str(message_id)

        # A crash after Resend took it: the row is found `sending`, queued again, and sent
        # with the same key. Its body changed meanwhile (the name), so Resend refuses a
        # second email (409) and the row counts as sent: still one email.
        async with committed_sessionmaker() as session:
            await session.execute(
                update(EmailMessage)
                .where(EmailMessage.id == message_id)
                .values(status=EmailStatus.sending, claimed_at=now - timedelta(minutes=11))
            )
            await session.execute(
                update(User).where(User.id == user.id).values(display_name="Leyla Renamed")
            )
            await session.commit()
        async with committed_sessionmaker() as session:
            assert await email_service.recover_stuck(session, now) == 1
            await session.commit()
        assert await workers[1].send_next(now)
        assert len(stub.requests) == 2 and len(stub.delivered) == 1
        assert stub.requests[1].headers["Idempotency-Key"] == str(message_id)
        async with committed_sessionmaker() as session:
            message = await session.get(EmailMessage, message_id)
            assert message is not None
            assert message.status is EmailStatus.sent
            assert message.provider_message_id == ALREADY_SENT_ID
            assert message.attempts == 2
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(EmailMessage).where(EmailMessage.user_id == user.id))
            await session.execute(delete(User).where(User.id == user.id))
            await session.commit()


# --- Unsubscribe links ---------------------------------------------------------------------


async def test_an_unsubscribe_link_turns_off_only_its_own_users_category(
    db_session: AsyncSession,
) -> None:
    ada = _user("ada-mail@example.com", "Ada")
    bob = _user("bob-mail@example.com", "Bob")
    db_session.add_all([ada, bob])
    await db_session.flush()
    settings = _settings()
    now = datetime.now(UTC)
    token = email_service.unsubscribe_token(settings, ada.id, EmailCategory.studio, now)

    async with _client(db_session, settings) as api:
        read = await api.get("/email/unsubscribe", params={"token": token})
        assert read.status_code == 200, read.text
        assert read.json() == {"category": "studio", "is_enabled": True}
        await db_session.refresh(ada)
        assert ada.is_studio_email_enabled  # reading the link changes nothing

        for _ in range(2):  # idempotent
            done = await api.post("/email/unsubscribe", params={"token": token})
            assert done.status_code == 200, done.text
            assert done.json() == {"category": "studio", "is_enabled": False}
        await db_session.refresh(ada)
        await db_session.refresh(bob)
        assert not ada.is_studio_email_enabled and ada.is_credits_email_enabled
        assert bob.is_studio_email_enabled and bob.is_credits_email_enabled

        # Forged: Bob's id under Ada's signature; signed with another secret; garbage.
        body, _, signature = token.partition(".")
        bob_body = base64.urlsafe_b64encode(
            base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
            .decode()
            .replace(str(ada.id), str(bob.id))
            .encode()
        ).rstrip(b"=")
        other_key = token_key("another-secret-another-secret-another-secret")
        forged = [
            f"{bob_body.decode()}.{signature}",
            make_token(other_key, bob.id, EmailCategory.studio, now=now),
            "not-a-token",
            token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB"),
        ]
        for bad in forged:
            for method in ("GET", "POST"):
                refused = await api.request(method, "/email/unsubscribe", params={"token": bad})
                assert refused.status_code == 422, (bad, refused.text)
                assert refused.json()["error"]["details"]["reason"] == "invalid"

        expired = email_service.unsubscribe_token(
            settings, bob.id, EmailCategory.credits, now - timedelta(days=366)
        )
        refused = await api.post("/email/unsubscribe", params={"token": expired})
        assert refused.status_code == 422
        assert refused.json()["error"]["details"]["reason"] == "expired"

    await db_session.refresh(bob)
    assert bob.is_studio_email_enabled and bob.is_credits_email_enabled
    with pytest.raises(ValueError):
        email_service.unsubscribe_token(settings, ada.id, EmailCategory.account, now)


# --- The webhook ---------------------------------------------------------------------------


async def test_the_webhook_refuses_a_bad_or_old_signature(db_session: AsyncSession) -> None:
    address = "Bounce-Me@Example.com"
    body = json.dumps(
        {
            "type": "email.bounced",
            "data": {"to": [address], "bounce": {"type": "Permanent"}},
        }
    ).encode()
    now = datetime.now(UTC)
    wrong_secret = "whsec_" + base64.b64encode(b"not-the-signing-key-at-all").decode()

    async def suppressed() -> list[str]:
        return list(await db_session.scalars(select(EmailSuppression.address)))

    async with _client(db_session, _settings()) as api:
        refused = [
            await api.post("/webhooks/resend", content=body),
            await api.post(
                "/webhooks/resend", content=body, headers=_signed(wrong_secret, body, at=now)
            ),
            await api.post(
                "/webhooks/resend",
                content=body,
                headers=_signed(WEBHOOK_SECRET, body, at=now - timedelta(minutes=6)),
            ),
            await api.post(
                "/webhooks/resend",
                content=body.replace(b"Permanent", b"Temporary"),
                headers=_signed(WEBHOOK_SECRET, body, at=now),
            ),
        ]
        assert [response.status_code for response in refused] == [401, 401, 401, 401]
        assert await suppressed() == []

        accepted = await api.post(
            "/webhooks/resend", content=body, headers=_signed(WEBHOOK_SECRET, body, at=now)
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json() == {"result": "suppressed"}
        assert await suppressed() == [address.lower()]

    # Without a webhook secret on the server, nothing is ever accepted.
    async with _client(db_session, _settings(resend_webhook_secret=SecretStr(""))) as api:
        response = await api.post(
            "/webhooks/resend", content=body, headers=_signed(WEBHOOK_SECRET, body, at=now)
        )
        assert response.status_code == 401


# --- Another user's data -------------------------------------------------------------------


async def test_an_email_never_carries_another_users_data(db_session: AsyncSession) -> None:
    ada = _user("ada-data@example.com", "Ada", credits_lasting=85)
    bob = _user("bob-data@example.com", "Bob", credits_lasting=98765)
    db_session.add_all([ada, bob])
    await db_session.flush()
    ada_project = make_project()
    ada_project.owner_id = ada.id
    ada_project.title = "Ada's lighthouse"
    bob_project = make_project()
    bob_project.owner_id = bob.id
    bob_project.title = "Bob's secret film"
    db_session.add_all([ada_project, bob_project])
    await db_session.flush()
    bob_render = RenderAsset(
        version=1,
        is_current=True,
        status=ContentStatus.approved,
        project=bob_project,
        file_path="projects/x/renders/v1.mp4",
        duration_ms=90_000,
    )
    bob_gift = CreditEntry(
        user_id=bob.id, kind=CreditEntryKind.gift, bucket=CreditBucket.lasting, delta=500
    )
    bob_refund = BillingTransaction(
        user_id=bob.id,
        provider=BillingProviderName.fake,
        external_id=f"txn_bob_{uuid.uuid4().hex}",
        kind=TransactionKind.credit_pack,
        status=TransactionStatus.refunded,
        amount_usd=Decimal("12.00"),
        refunded_usd=Decimal("12.00"),
        credits=1000,
        billed_at=datetime.now(UTC),
    )
    ada_refund = BillingTransaction(
        user_id=ada.id,
        provider=BillingProviderName.fake,
        external_id=f"txn_ada_{uuid.uuid4().hex}",
        kind=TransactionKind.subscription,
        status=TransactionStatus.refunded,
        amount_usd=Decimal("12.00"),
        refunded_usd=Decimal("12.00"),
        billed_at=datetime.now(UTC),
    )
    db_session.add_all([bob_render, bob_gift, bob_refund, ada_refund])
    await db_session.flush()

    settings = _settings()
    now = datetime.now(UTC)

    def message(kind: EmailKind, payload: dict[str, Any]) -> EmailMessage:
        row = EmailMessage(
            id=uuid.uuid4(),
            user_id=ada.id,
            kind=kind,
            category=category_of(kind),
            to_address=ada.email or "",
            dedupe_key=f"test:{uuid.uuid4()}",
            status=EmailStatus.queued,
            payload=payload,
            attempts=0,
        )
        db_session.add(row)
        return row

    naming_bob = [
        message(EmailKind.work_paused, {"project_id": str(bob_project.id), "clip_count": 2}),
        message(
            EmailKind.video_ready,
            {"render_id": str(bob_render.id), "source": "render", "resolution": "720p"},
        ),
        message(
            EmailKind.credits_returned,
            {
                "project_id": str(bob_project.id),
                "items": [
                    {"job_id": str(uuid.uuid4()), "work": "clip", "scene_id": None, "credits": 9}
                ],
            },
        ),
        message(EmailKind.credits_gifted, {"entry_id": str(bob_gift.id)}),
        message(
            EmailKind.credits_removed,
            {"transaction_id": str(bob_refund.id), "credits": 900, "refunded_usd": "12.00"},
        ),
    ]
    await db_session.flush()
    for row in naming_bob:
        prepared = await email_service.prepare(db_session, row, settings, now)
        assert isinstance(prepared, email_service.Skip), row.kind
        assert prepared.status is EmailStatus.skipped

    own = message(
        EmailKind.work_paused,
        {"project_id": str(ada_project.id), "clip_count": 2, "credits_needed": 320},
    )
    await db_session.flush()
    prepared = await email_service.prepare(db_session, own, settings, now)
    assert isinstance(prepared, email_service.Ready)
    text = f"{prepared.email.subject}\n{prepared.email.html}\n{prepared.email.text}"
    assert "Ada&#x27;s lighthouse" in prepared.email.html or "Ada's lighthouse" in text
    assert "Bob" not in text and "98,765" not in text and "98765" not in text
    assert prepared.email.to == ada.email

    # M52: her own refund: what was refunded, the credits removed, her balance now.
    removed = message(
        EmailKind.credits_removed,
        {"transaction_id": str(ada_refund.id), "credits": 900, "refunded_usd": "12.00"},
    )
    await db_session.flush()
    prepared = await email_service.prepare(db_session, removed, settings, now)
    assert isinstance(prepared, email_service.Ready)
    text = prepared.email.text
    assert prepared.email.subject == "Your refund went through"
    assert "$12.00" in text and "900" in text and "85" in text
    assert "unused credits of that billing period" in text
    assert "98,765" not in text and "98765" not in text


# --- Secrets -------------------------------------------------------------------------------


async def test_resends_key_and_webhook_secret_never_leave(
    db_session: AsyncSession, committed_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    secret_body = WEBHOOK_SECRET.removeprefix("whsec_")
    leaky = (
        f"API key {TEST_RESEND_KEY} is not valid; your webhook secret {WEBHOOK_SECRET} "
        f"was seen with {secret_body}"
    )
    stub = ResendHttpStub(
        replies=[
            httpx.Response(
                422, json={"statusCode": 422, "name": "validation_error", "message": leaky}
            )
        ]
    )
    settings = _settings(
        email_provider="resend",
        resend_api_key=SecretStr(TEST_RESEND_KEY),
    )
    async with committed_sessionmaker() as session:
        user = _user(f"secret-{uuid.uuid4().hex[:8]}@example.com", "Ada Secret")
        session.add(user)
        await session.commit()
    responses: list[str] = []
    try:
        with capturing_logs() as captured:
            app_client = _client(db_session, settings)  # registers the platform's secrets
            async with committed_sessionmaker() as session:
                await email_service.queue_welcome(session, user)
                await session.commit()
            worker = EmailWorker(committed_sessionmaker, _dispatcher(stub), settings)
            assert await worker.send_next(datetime.now(UTC))

            # The key travels only in the Authorization header.
            (request,) = stub.requests
            assert request.headers["Authorization"] == f"Bearer {TEST_RESEND_KEY}"
            assert TEST_RESEND_KEY not in request.content.decode()

            async with committed_sessionmaker() as session:
                stored = await session.scalar(
                    select(EmailMessage).where(EmailMessage.user_id == user.id)
                )
                assert stored is not None and stored.status is EmailStatus.failed
                stored_error = stored.error or ""
            assert "422" in stored_error

            admin = User(email=ADMIN, display_name="Root", role=UserRole.admin, acknowledgements=[])
            db_session.add(admin)
            await db_session.flush()
            async with app_client as api:
                # A webhook whose "signature" is the secret itself, and a bad one.
                for headers in (
                    {"svix-id": "x", "svix-timestamp": "1", "svix-signature": WEBHOOK_SECRET},
                    _signed(WEBHOOK_SECRET, b"{}", at=datetime.now(UTC) - timedelta(hours=1)),
                ):
                    response = await api.post("/webhooks/resend", content=b"{}", headers=headers)
                    assert response.status_code == 401
                    responses.append(f"{response.headers}\n{response.text}")
                login = await api.post("/auth/admin/dev-login", json={"email": ADMIN})
                assert login.status_code == 200, login.text
                for path in (
                    "/admin/emails",
                    "/admin/emails/templates",
                    "/admin/emails/templates/welcome",
                ):
                    response = await api.get(path)
                    assert response.status_code == 200, (path, response.text)
                    responses.append(f"{response.headers}\n{response.text}")
                responses.append((await api.get("http://test/openapi.json")).text)

        logs = captured.stream.getvalue()
        raw = "\n".join(
            f"{record.msg} {record.args} {record.exc_text}" for record in captured.records
        )
        for secret in (TEST_RESEND_KEY, WEBHOOK_SECRET, secret_body):
            for where, haystack in (
                ("the stored error", stored_error),
                ("the logs", logs),
                ("a raw log record", raw),
                ("an API response", "\n".join(responses)),
            ):
                assert secret not in haystack, f"A Resend secret appears in {where}"
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(EmailMessage).where(EmailMessage.user_id == user.id))
            await session.execute(delete(User).where(User.id == user.id))
            await session.commit()
