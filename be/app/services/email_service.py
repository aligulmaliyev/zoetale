"""M50: product emails (`plans/milestones/M50/M50-decisions.md`).

- **Queueing** (the hooks): a row in `email_messages`, inserted in the same transaction as
  the moment it reports, once per `dedupe_key` (`INSERT … ON CONFLICT DO NOTHING`). A row
  holds ids and the user's own numbers, never a rendered email. Nothing is sent here: the
  email worker sends.
- **Building** (`prepare`): when the worker takes a row it decides whether it may go
  (email on, the reader's switch, the suppression list, the data still there and still the
  same user's) and renders it then, so a user who turns Studio mail off before an
  aggregated email goes out gets nothing.
- Preferences, one-click unsubscribe, the Resend webhook, and the admin panel's reads.

Every hook is best effort: a savepoint around it, so a failed insert never breaks the work
it reports on (logged).
"""

import base64
import binascii
import hashlib
import hmac
import logging
import math
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.enums import (
    CreditEntryKind,
    EmailCategory,
    EmailKind,
    EmailStatus,
    JobStatus,
    JobType,
    NotificationEvent,
    NotificationLevel,
    SuppressionReason,
    TransactionKind,
    UserStatus,
)
from app.db.models.asset import (
    AudioAsset,
    CompilationRenderAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.billing import BillingTransaction, CreditEntry, CreditPack, Plan, PlanPrice
from app.db.models.compilation import Compilation
from app.db.models.dialogue_line import DialogueLine
from app.db.models.email import EmailMessage, EmailSuppression
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.user import User
from app.email.addresses import mask_email, mask_emails_in, normalize_address
from app.email.badges import (
    can_turn_off,
    category_of,
    pill_of,
    sender_local_part,
)
from app.email.layout import Footer, Frame
from app.email.samples import sample_data
from app.email.templates import (
    AccountDeletedData,
    BalanceLowData,
    CreditsGiftedData,
    CreditsRemovedData,
    CreditsReturnedData,
    EmailData,
    ExportReadyData,
    RenderedEmail,
    VideoReadyData,
    WelcomeData,
    Work,
    WorkPausedData,
    render_email,
)
from app.email.tokens import TokenError, make_token, read_token, token_key
from app.errors import InvalidInputError, InvalidSignatureError, NotFoundError
from app.providers.base import OutgoingEmail
from app.security.redaction import redact
from app.services import credits, notifications
from app.services.project_settings import effective_settings
from app.services.state_machine import set_email_status
from app.studio_urls import studio_url

logger = logging.getLogger(__name__)

# A worker that took a row and never finished it (a crash mid-send): queued again.
STUCK_SENDING = timedelta(minutes=10)
WORK_PAUSED_DELAY = timedelta(minutes=5)
WORK_PAUSED_COOLDOWN = timedelta(hours=24)
WEBHOOK_TOLERANCE_SECONDS = 300
LOG_PAGE_SIZE = 50
TEST_SUBJECT_PREFIX = "[Test] "
_ERROR_MAX_CHARS = 500
# Ledger entries that top the balance up (a plan, a pack, a grant, a gift).
TOP_UP_KINDS = (
    CreditEntryKind.grant_monthly,
    CreditEntryKind.grant_once,
    CreditEntryKind.purchase,
    CreditEntryKind.admin_grant,
    CreditEntryKind.gift,
)
GIFT_KINDS = (CreditEntryKind.admin_grant, CreditEntryKind.gift)
# The jobs a returned-credits email names (work a user started and sees); automatic checks
# and drafts return their few credits silently.
_RETURNED_WORK: dict[JobType, Work] = {
    JobType.generate_clip: "clip",
    JobType.generate_image: "image",
    JobType.generate_audio: "voiceover",
    JobType.generate_line_audio: "voiceover",
    JobType.generate_script: "script",
    JobType.generate_character_design: "design",
    JobType.generate_music: "step",
    JobType.generate_ambience: "step",
    JobType.generate_thumbnail: "step",
}
# The project page that shows each kind of work.
_WORK_PAGES: dict[str, str] = {
    "clip": "/animation",
    "image": "/storyboard",
    "voiceover": "/voiceover",
    "script": "/script",
}
_SCENE_ASSETS: dict[JobType, type[ImageAsset] | type[AudioAsset] | type[VideoClipAsset]] = {
    JobType.generate_clip: VideoClipAsset,
    JobType.generate_image: ImageAsset,
    JobType.generate_audio: AudioAsset,
}


# --- Queueing ------------------------------------------------------------------------------


@asynccontextmanager
async def _best_effort(session: AsyncSession, what: str) -> AsyncIterator[None]:
    """A savepoint: a failed email never undoes (or breaks) the work it reports on."""
    try:
        async with session.begin_nested():
            yield
    except Exception:
        logger.exception("Could not queue the %s email", what)


async def queue_email(
    session: AsyncSession,
    *,
    kind: EmailKind,
    to_address: str,
    dedupe_key: str,
    user_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    send_after: datetime | None = None,
) -> uuid.UUID | None:
    """Insert the row once per `dedupe_key`; None when it was already there."""
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "kind": kind,
        "category": category_of(kind),
        "to_address": normalize_address(to_address),
        "dedupe_key": dedupe_key,
        "status": EmailStatus.queued,
        "payload": payload or {},
        "attempts": 0,
    }
    if send_after is not None:
        values["send_after"] = send_after
    statement = (
        pg_insert(EmailMessage)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[EmailMessage.dedupe_key])
        .returning(EmailMessage.id)
    )
    return await session.scalar(statement)


async def _merge_into_queued(
    session: AsyncSession, dedupe_key: str, merge: Callable[[dict[str, Any]], dict[str, Any]]
) -> bool:
    """Fold more of the same moment into a row that has not gone yet."""
    message = await session.scalar(
        select(EmailMessage)
        .where(EmailMessage.dedupe_key == dedupe_key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if message is None or message.status is not EmailStatus.queued:
        return False
    message.payload = merge(dict(message.payload))
    return True


async def _user_address(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    """The user, when they can get mail (an address, not an admin-only test account)."""
    user = await session.get(User, user_id)
    if user is None or not user.email or user.status is not UserStatus.active:
        return None
    return user


def _hour_start(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


async def queue_welcome(session: AsyncSession, user: User) -> None:
    """A new account (`auth_service.sign_in`)."""
    if not user.email:
        return
    async with _best_effort(session, "welcome"):
        await queue_email(
            session,
            kind=EmailKind.welcome,
            to_address=user.email,
            dedupe_key=f"welcome:{user.id}",
            user_id=user.id,
        )


async def queue_video_ready(
    session: AsyncSession,
    job: Job,
    *,
    render_id: uuid.UUID,
    is_compilation: bool,
    resolution: str,
    now: datetime | None = None,
) -> None:
    """A render or compilation render saved by a job the user waited on long enough."""
    settings = get_settings()
    moment = now or datetime.now(UTC)
    if (moment - job.created_at).total_seconds() < settings.email_ready_min_seconds:
        return
    # M51: the bell too (whatever the email switches say).
    async with _best_effort(session, "video ready notification"):
        await _notify_video_ready(session, job, render_id=render_id, is_compilation=is_compilation)
    async with _best_effort(session, "video ready"):
        user = await _user_address(session, job.owner_id)
        if user is None or user.email is None:
            return
        source = "compilation" if is_compilation else "render"
        await queue_email(
            session,
            kind=EmailKind.video_ready,
            to_address=user.email,
            dedupe_key=f"video_ready:{source}:{render_id}",
            user_id=user.id,
            payload={"render_id": str(render_id), "source": source, "resolution": resolution},
        )


async def _notify_video_ready(
    session: AsyncSession, job: Job, *, render_id: uuid.UUID, is_compilation: bool
) -> None:
    if is_compilation:
        row = (
            await session.execute(
                select(Compilation.title, Compilation.series_id)
                .join(
                    CompilationRenderAsset, CompilationRenderAsset.compilation_id == Compilation.id
                )
                .where(CompilationRenderAsset.id == render_id)
            )
        ).first()
        if row is None:
            return
        title, series_id = row
        link = notifications.studio_path(f"/series/{series_id}/export")
    else:
        project_title = await session.scalar(
            select(Project.title).where(Project.id == job.project_id)
        )
        if project_title is None:
            return
        title = project_title
        link = notifications.studio_path(f"/projects/{job.project_id}/render")
    source = "compilation" if is_compilation else "render"
    await notifications.notify(
        session,
        user_id=job.owner_id,
        event=NotificationEvent.video_ready,
        dedupe_key=f"video_ready:{source}:{render_id}",
        data={"title": title, "is_compilation": is_compilation},
        link=link,
        level=NotificationLevel.success,
    )


async def queue_export_ready(session: AsyncSession, job: Job) -> None:
    """A series ZIP written."""
    async with _best_effort(session, "export ready notification"):
        title = await session.scalar(select(Series.title).where(Series.id == job.series_id))
        if title is not None:
            await notifications.notify(
                session,
                user_id=job.owner_id,
                event=NotificationEvent.export_ready,
                dedupe_key=f"export_ready:{job.id}",
                data={"title": title},
                link=notifications.studio_path(f"/series/{job.series_id}/export"),
                level=NotificationLevel.success,
            )
    async with _best_effort(session, "export ready"):
        user = await _user_address(session, job.owner_id)
        if user is None or user.email is None:
            return
        await queue_email(
            session,
            kind=EmailKind.export_ready,
            to_address=user.email,
            dedupe_key=f"export_ready:{job.id}",
            user_id=user.id,
            payload={"job_id": str(job.id)},
        )


async def queue_work_paused(
    session: AsyncSession, project: Project, *, needed: int, now: datetime | None = None
) -> None:
    """An automatic clip skipped for `insufficient_credits`: one email per project per 24
    hours, collected for 5 minutes (one approval of many scenes is one email)."""
    moment = now or datetime.now(UTC)

    def count(data: dict[str, Any]) -> dict[str, Any]:
        data["clip_count"] = int(data.get("clip_count", 0)) + 1
        data["credits_needed"] = int(data.get("credits_needed", 0)) + max(needed, 0)
        return data

    await notifications.notify(
        session,
        user_id=project.owner_id,
        event=NotificationEvent.work_paused,
        dedupe_key=f"work_paused:{project.id}:{moment.date().isoformat()}",
        data=count({"title": project.title, "project_id": str(project.id)}),
        link=notifications.studio_path("/billing"),
        level=NotificationLevel.warning,
        merge=count,
    )
    async with _best_effort(session, "work paused"):
        user = await _user_address(session, project.owner_id)
        if user is None or user.email is None:
            return

        def add(payload: dict[str, Any]) -> dict[str, Any]:
            payload["clip_count"] = int(payload.get("clip_count", 0)) + 1
            payload["credits_needed"] = int(payload.get("credits_needed", 0)) + max(needed, 0)
            return payload

        recent = await session.scalar(
            select(EmailMessage.dedupe_key)
            .where(
                EmailMessage.kind == EmailKind.work_paused,
                EmailMessage.user_id == user.id,
                EmailMessage.payload["project_id"].astext == str(project.id),
                EmailMessage.created_at > moment - WORK_PAUSED_COOLDOWN,
            )
            .order_by(EmailMessage.created_at.desc())
            .limit(1)
        )
        if recent is not None:
            await _merge_into_queued(session, recent, add)
            return
        dedupe_key = f"work_paused:{project.id}:{_hour_start(moment).isoformat()}"
        inserted = await queue_email(
            session,
            kind=EmailKind.work_paused,
            to_address=user.email,
            dedupe_key=dedupe_key,
            user_id=user.id,
            payload=add({"project_id": str(project.id)}),
            send_after=moment + WORK_PAUSED_DELAY,
        )
        if inserted is None:
            await _merge_into_queued(session, dedupe_key, add)


async def _scene_of(session: AsyncSession, job: Job) -> uuid.UUID | None:
    if job.target_id is None:
        return None
    if job.job_type is JobType.generate_line_audio:
        return await session.scalar(
            select(DialogueLine.scene_id)
            .join(LineAudioAsset, LineAudioAsset.line_id == DialogueLine.id)
            .where(LineAudioAsset.id == job.target_id)
        )
    model = _SCENE_ASSETS.get(job.job_type)
    if model is None:
        return None
    return await session.scalar(select(model.scene_id).where(model.id == job.target_id))


async def queue_credits_returned(
    session: AsyncSession, job_id: uuid.UUID, returned: int, *, now: datetime | None = None
) -> None:
    """A paid job failed on our side and was charged less than it held: one email per
    project (or series) per clock hour, sent when the hour ends."""
    if returned <= 0:
        return
    moment = now or datetime.now(UTC)
    async with _best_effort(session, "credits returned notification"):
        await _notify_credits_returned(session, job_id, returned, moment)
    async with _best_effort(session, "credits returned"):
        job = await session.get(Job, job_id)
        if job is None or job.job_type not in _RETURNED_WORK:
            return
        user = await _user_address(session, job.owner_id)
        if user is None or user.email is None or credits.is_unlimited(user):
            return
        if job.project_id is not None:
            owner_key, owner = "project_id", job.project_id
        elif job.series_id is not None:
            owner_key, owner = "series_id", job.series_id
        else:
            return
        scene_id = await _scene_of(session, job)
        item = {
            "job_id": str(job.id),
            "work": _RETURNED_WORK[job.job_type],
            "scene_id": str(scene_id) if scene_id else None,
            "credits": returned,
        }

        def add(payload: dict[str, Any]) -> dict[str, Any]:
            items = [
                entry for entry in payload.get("items", []) if entry["job_id"] != item["job_id"]
            ]
            payload["items"] = [*items, item]
            return payload

        hour = _hour_start(moment)
        dedupe_key = f"credits_returned:{owner}:{hour.isoformat()}"
        inserted = await queue_email(
            session,
            kind=EmailKind.credits_returned,
            to_address=user.email,
            dedupe_key=dedupe_key,
            user_id=user.id,
            payload=add({owner_key: str(owner)}),
            send_after=hour + timedelta(hours=1),
        )
        if inserted is None:
            await _merge_into_queued(session, dedupe_key, add)


async def _notify_credits_returned(
    session: AsyncSession, job_id: uuid.UUID, returned: int, moment: datetime
) -> None:
    job = await session.get(Job, job_id)
    if job is None or job.job_type not in _RETURNED_WORK:
        return
    user = await session.get(User, job.owner_id)
    if user is None or credits.is_unlimited(user):
        return
    work = _RETURNED_WORK[job.job_type]
    if job.project_id is not None:
        owner = job.project_id
        title = await session.scalar(select(Project.title).where(Project.id == owner))
        link = notifications.studio_path(f"/projects/{owner}{_WORK_PAGES.get(work, '')}")
    elif job.series_id is not None:
        owner = job.series_id
        title = await session.scalar(select(Series.title).where(Series.id == owner))
        page = "/characters" if work == "design" else "/episodes"
        link = notifications.studio_path(f"/series/{owner}{page}")
    else:
        return

    def add(data: dict[str, Any]) -> dict[str, Any]:
        items = {**data.get("items", {}), str(job_id): returned}
        data["items"] = items
        data["credits"] = sum(int(value) for value in items.values())
        data["count"] = len(items)
        return data

    await notifications.notify(
        session,
        user_id=user.id,
        event=NotificationEvent.credits_returned,
        dedupe_key=f"credits_returned:{owner}:{_hour_start(moment).isoformat()}",
        data=add({"title": title or ""}),
        link=link,
        merge=add,
    )


async def queue_credits_gifted(
    session: AsyncSession,
    user: User,
    entry: CreditEntry,
    *,
    is_popup: bool = False,
    gift_name: dict[str, str] | None = None,
) -> None:
    """A gift or an admin's grant (`credits.grant`): one email per ledger entry, and (M51)
    a notification, opened as a pop-up when `is_popup`."""
    if entry.kind not in GIFT_KINDS or entry.delta <= 0 or credits.is_unlimited(user):
        return
    async with _best_effort(session, "credits gifted notification"):
        await session.flush([entry])
        await notifications.notify(
            session,
            user_id=user.id,
            event=NotificationEvent.credits_gifted,
            dedupe_key=f"credits_gifted:{entry.id}",
            data={
                "credits": entry.delta,
                "gift_name": gift_name,
                "is_admin_grant": entry.kind is CreditEntryKind.admin_grant,
            },
            link=notifications.studio_path("/billing"),
            level=NotificationLevel.success,
            is_popup=is_popup,
        )
    if not user.email or user.status is not UserStatus.active:
        return
    async with _best_effort(session, "credits gifted"):
        await session.flush([entry])
        await queue_email(
            session,
            kind=EmailKind.credits_gifted,
            to_address=user.email,
            dedupe_key=f"credits_gifted:{entry.id}",
            user_id=user.id,
            payload={"entry_id": str(entry.id)},
        )


async def _payment_item_name(
    session: AsyncSession, transaction: BillingTransaction
) -> dict[str, str]:
    """A payment's plan or pack name, `{"en", "az"}` (empty when it is gone)."""
    if transaction.credit_pack_id is not None:
        pack = await session.get(CreditPack, transaction.credit_pack_id)
        return dict(pack.name) if pack is not None else {}
    if transaction.plan_price_id is not None:
        price = await session.get(PlanPrice, transaction.plan_price_id)
        plan = await session.get(Plan, price.plan_id) if price is not None else None
        return dict(plan.name) if plan is not None else {}
    return {}


async def queue_credits_removed(
    session: AsyncSession,
    transaction: BillingTransaction,
    removed: int,
    *,
    amount_usd: Decimal,
    refund_key: str,
) -> None:
    """M52: a refund took back unused credits (a subscription period's or a pack's): one
    notification and one email per refund, only when credits were removed."""
    if removed <= 0 or transaction.user_id is None:
        return
    user = await session.get(User, transaction.user_id)
    if user is None or credits.is_unlimited(user):
        return
    dedupe_key = f"credits_removed:{transaction.id}:{refund_key}"
    is_pack = transaction.kind is TransactionKind.credit_pack
    async with _best_effort(session, "credits removed notification"):
        await notifications.notify(
            session,
            user_id=user.id,
            event=NotificationEvent.credits_removed,
            dedupe_key=dedupe_key,
            data={
                "credits": removed,
                "is_pack": is_pack,
                "item": await _payment_item_name(session, transaction),
                "refunded_usd": str(amount_usd),
            },
            link=notifications.studio_path("/billing"),
            level=NotificationLevel.info,
        )
    if not user.email or user.status is not UserStatus.active:
        return
    async with _best_effort(session, "credits removed"):
        await queue_email(
            session,
            kind=EmailKind.credits_removed,
            to_address=user.email,
            dedupe_key=dedupe_key,
            user_id=user.id,
            payload={
                "transaction_id": str(transaction.id),
                "credits": removed,
                "refunded_usd": str(amount_usd),
            },
        )


async def _latest_top_up(session: AsyncSession, user_id: uuid.UUID) -> CreditEntry | None:
    return await session.scalar(
        select(CreditEntry)
        .where(
            CreditEntry.user_id == user_id,
            CreditEntry.kind.in_(TOP_UP_KINDS),
            CreditEntry.delta > 0,
        )
        .order_by(CreditEntry.created_at.desc(), CreditEntry.id.desc())
        .limit(1)
    )


async def queue_balance_low(session: AsyncSession, user: User) -> None:
    """A charge (`credits.settle_job`) left the available balance under the threshold: once
    per top-up."""
    settings = get_settings()
    if credits.is_unlimited(user) or user.status is not UserStatus.active:
        return
    async with _best_effort(session, "balance low"):
        held = await credits.held_credits(session, user.id, credits.current_pricing())
        available = max(0, user.credits_monthly + user.credits_lasting - held)
        if available >= settings.email_low_balance_credits:
            return
        top_up = await _latest_top_up(session, user.id)
        dedupe_key = f"balance_low:{user.id}:{top_up.id if top_up else 'none'}"
        await notifications.notify(
            session,
            user_id=user.id,
            event=NotificationEvent.balance_low,
            dedupe_key=dedupe_key,
            data={"available": available},
            link=notifications.studio_path("/billing"),
            level=NotificationLevel.warning,
        )
        if not user.email:
            return
        await queue_email(
            session,
            kind=EmailKind.balance_low,
            to_address=user.email,
            dedupe_key=dedupe_key,
            user_id=user.id,
        )


async def queue_account_deleted(session: AsyncSession, user: User) -> None:
    """`finish_account_deletions`, before the user row goes: the address stays on this one
    row until it is sent (then masked); every other email row of the user is masked now."""
    async with _best_effort(session, "account deleted"):
        own_key = f"account_deleted:{user.id}"
        others = await session.scalars(
            select(EmailMessage).where(
                EmailMessage.user_id == user.id, EmailMessage.dedupe_key != own_key
            )
        )
        for message in others:
            message.to_address = mask_email(message.to_address)
        if user.email:
            await queue_email(
                session,
                kind=EmailKind.account_deleted,
                to_address=user.email,
                dedupe_key=own_key,
                user_id=user.id,
                # M51: an admin closed it (the email says so).
                payload={"by_admin": user.closed_by_admin_at is not None},
            )


async def queue_test_email(session: AsyncSession, admin: User, kind: EmailKind) -> uuid.UUID:
    """The admin panel's "Send a test to me": the canvas's sample, to the admin's own
    address. Obeys `EMAIL_ENABLED` and the suppression list, nothing else."""
    if not admin.email:
        raise InvalidInputError("Your account has no email address.", {"reason": "no_address"})
    message_id = await queue_email(
        session,
        kind=kind,
        to_address=admin.email,
        dedupe_key=f"test:{kind.value}:{uuid.uuid4()}",
        user_id=admin.id,
        payload={"is_test": True},
    )
    if message_id is None:
        raise AssertionError("A test email's key is new every time.")
    return message_id


# --- Building at send time -----------------------------------------------------------------


@dataclass(frozen=True)
class Skip:
    status: Literal[EmailStatus.skipped, EmailStatus.suppressed]
    reason: str


@dataclass(frozen=True)
class Ready:
    rendered: RenderedEmail
    email: OutgoingEmail


class _GoneError(Exception):
    """The data an email names is gone, or is not this user's: the email is skipped."""


def logo_url(settings: Settings) -> str:
    return settings.email_logo_url or (
        f"{settings.public_base_url.rstrip('/')}/brand/zoetale-email-logo.png"
    )


def coin_url(settings: Settings) -> str:
    return settings.email_coin_url or (
        f"{settings.public_base_url.rstrip('/')}/brand/zoetale-email-credit.png"
    )


def unsubscribe_token(
    settings: Settings, user_id: uuid.UUID, category: EmailCategory, now: datetime
) -> str:
    return make_token(
        token_key(settings.session_secret.get_secret_value()), user_id, category, now=now
    )


def _frame(
    settings: Settings, category: EmailCategory, user_id: uuid.UUID | None, now: datetime
) -> tuple[Frame, str | None]:
    """The frame, and the one-click unsubscribe URL for the `List-Unsubscribe` header."""
    base = settings.public_base_url.rstrip("/")
    if not can_turn_off(category) or user_id is None:
        footer = Footer(support_address=settings.email_reply_to)
        return Frame(logo_url(settings), coin_url(settings), footer), None
    token = unsubscribe_token(settings, user_id, category, now)
    footer = Footer(
        support_address=settings.email_reply_to,
        settings_url=studio_url(base, "/account#emails"),
        unsubscribe_url=f"{base}/unsubscribe?token={token}",
    )
    one_click = f"{base}/api/v1/email/unsubscribe?token={token}"
    return Frame(logo_url(settings), coin_url(settings), footer), one_click


def sender_address(settings: Settings, category: EmailCategory) -> str:
    return f"Zoetale <{sender_local_part(category)}@{settings.email_domain}>"


def _first_name(display_name: str) -> str | None:
    words = display_name.split()
    return words[0] if words else None


async def _available(session: AsyncSession, user_id: uuid.UUID) -> int:
    return (await credits.balance(session, user_id, credits.current_pricing())).available


async def _owned_project(session: AsyncSession, user_id: uuid.UUID, value: object) -> Project:
    try:
        project_id = uuid.UUID(str(value))
    except ValueError:
        raise _GoneError("The project is gone.") from None
    project = await session.scalar(
        select(Project).where(Project.id == project_id, Project.owner_id == user_id)
    )
    if project is None:
        raise _GoneError("The project is gone or is not this user's.")
    return project


async def _owned_series(session: AsyncSession, user_id: uuid.UUID, value: object) -> Series:
    try:
        series_id = uuid.UUID(str(value))
    except ValueError:
        raise _GoneError("The series is gone.") from None
    series = await session.scalar(
        select(Series).where(Series.id == series_id, Series.owner_id == user_id)
    )
    if series is None:
        raise _GoneError("The series is gone or is not this user's.")
    return series


def _uuid(value: object) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise _GoneError("The email names something that is not there.") from None


async def _video_ready(
    session: AsyncSession, message: EmailMessage, user: User, base: str
) -> VideoReadyData:
    payload = message.payload
    render_id = _uuid(payload.get("render_id"))
    resolution = str(payload.get("resolution") or "")
    if payload.get("source") == "compilation":
        compilation_render = await session.get(CompilationRenderAsset, render_id)
        if compilation_render is None or compilation_render.file_path is None:
            raise _GoneError("The video is gone.")
        compilation = await session.get(Compilation, compilation_render.compilation_id)
        if compilation is None:
            raise _GoneError("The video is gone.")
        series = await _owned_series(session, user.id, compilation.series_id)
        return VideoReadyData(
            title=compilation.title,
            duration_ms=compilation_render.duration_ms or 0,
            aspect_ratio=series.aspect_ratio,
            resolution=resolution or series.video_resolution.value,
            part_count=len(compilation_render.render_snapshot),
            is_compilation=True,
            url=studio_url(base, f"/series/{series.id}/export"),
        )
    render = await session.get(RenderAsset, render_id)
    if render is None or render.file_path is None:
        raise _GoneError("The video is gone.")
    project = await _owned_project(session, user.id, render.project_id)
    project_settings = effective_settings(project)
    scenes = await session.scalar(
        select(func.count()).select_from(Scene).where(Scene.project_id == project.id)
    )
    return VideoReadyData(
        title=project.title,
        duration_ms=render.duration_ms or 0,
        aspect_ratio=str(project_settings.aspect_ratio),
        resolution=resolution or project_settings.video_resolution.value,
        part_count=int(scenes or 0),
        is_compilation=False,
        url=studio_url(base, f"/projects/{project.id}/render"),
    )


async def _export_ready(
    session: AsyncSession, message: EmailMessage, user: User, base: str, settings: Settings
) -> ExportReadyData:
    job = await session.scalar(
        select(Job).where(
            Job.id == _uuid(message.payload.get("job_id")),
            Job.owner_id == user.id,
            Job.job_type == JobType.export_series_zip,
            Job.status == JobStatus.succeeded,
        )
    )
    if job is None or job.series_id is None or not job.result:
        raise _GoneError("The export is gone or is not this user's.")
    series = await _owned_series(session, user.id, job.series_id)
    finished = job.finished_at or job.updated_at
    hours = settings.export_max_age_hours
    return ExportReadyData(
        series_title=series.title,
        episode_count=int(job.result.get("episode_count", 0)),
        size_bytes=int(job.result.get("size_bytes", 0)),
        expires_at=(finished + timedelta(hours=hours)).astimezone(UTC),
        hours_kept=math.ceil(hours),
        url=studio_url(base, f"/series/{series.id}/export"),
    )


def _returned_work(items: Sequence[Mapping[str, Any]]) -> Work:
    kinds = {str(item.get("work")) for item in items}
    if len(kinds) == 1:
        (only,) = kinds
        if only in ("clip", "image", "voiceover", "script", "design", "step"):
            return only  # type: ignore[return-value]
    return "step"


async def _credits_returned(
    session: AsyncSession, message: EmailMessage, user: User, base: str
) -> CreditsReturnedData:
    items: list[Mapping[str, Any]] = list(message.payload.get("items", []))
    if not items:
        raise _GoneError("Nothing was returned.")
    work = _returned_work(items)
    scene_ids = {_uuid(item["scene_id"]) for item in items if item.get("scene_id")}
    scene_numbers: tuple[int, ...] = ()
    if "project_id" in message.payload:
        project = await _owned_project(session, user.id, message.payload["project_id"])
        title = project.title
        if scene_ids:
            positions = await session.scalars(
                select(Scene.position).where(
                    Scene.project_id == project.id, Scene.id.in_(scene_ids)
                )
            )
            scene_numbers = tuple(sorted(position + 1 for position in positions))
        url = studio_url(base, f"/projects/{project.id}{_WORK_PAGES.get(work, '')}")
    else:
        series = await _owned_series(session, user.id, message.payload.get("series_id"))
        title = series.title
        page = "/characters" if work == "design" else "/episodes"
        url = studio_url(base, f"/series/{series.id}{page}")
    return CreditsReturnedData(
        title=title,
        work=work,
        scene_numbers=scene_numbers,
        failed_count=len(items),
        credits=sum(int(item.get("credits", 0)) for item in items),
        balance=await _available(session, user.id),
        url=url,
    )


async def _build_data(
    session: AsyncSession, message: EmailMessage, user: User | None, settings: Settings
) -> EmailData:
    base = settings.public_base_url.rstrip("/")
    kind = message.kind
    if message.payload.get("is_test"):
        return sample_data(
            kind, studio_url=studio_url(base), admin_url=settings.admin_public_base_url
        )
    if kind is EmailKind.account_deleted:
        return AccountDeletedData(by_admin=bool(message.payload.get("by_admin")))
    if kind in (EmailKind.admin_digest, EmailKind.admin_alert):
        from app.services.admin_email_digest import data_from_payload

        return data_from_payload(kind, message.payload)
    if user is None:
        raise _GoneError("The user is gone.")
    match kind:
        case EmailKind.welcome:
            return WelcomeData(
                first_name=_first_name(user.display_name), studio_url=studio_url(base)
            )
        case EmailKind.video_ready:
            return await _video_ready(session, message, user, base)
        case EmailKind.export_ready:
            return await _export_ready(session, message, user, base, settings)
        case EmailKind.work_paused:
            project = await _owned_project(session, user.id, message.payload.get("project_id"))
            return WorkPausedData(
                project_title=project.title,
                clip_count=int(message.payload.get("clip_count", 0)),
                credits_needed=int(message.payload.get("credits_needed", 0)),
                balance=await _available(session, user.id),
                url=studio_url(base, "/billing"),
            )
        case EmailKind.credits_returned:
            return await _credits_returned(session, message, user, base)
        case EmailKind.credits_gifted:
            entry = await session.get(CreditEntry, _uuid(message.payload.get("entry_id")))
            if entry is None or entry.user_id != user.id or entry.kind not in GIFT_KINDS:
                raise _GoneError("The gift is gone or is not this user's.")
            return CreditsGiftedData(
                credits=entry.delta,
                balance=await _available(session, user.id),
                url=studio_url(base),
            )
        case EmailKind.credits_removed:
            transaction = await session.get(
                BillingTransaction, _uuid(message.payload.get("transaction_id"))
            )
            if transaction is None or transaction.user_id != user.id:
                raise _GoneError("The refunded payment is gone or is not this user's.")
            name = await _payment_item_name(session, transaction)
            return CreditsRemovedData(
                credits=int(message.payload.get("credits", 0)),
                item=name.get("en") or "Zoetale",
                is_pack=transaction.kind is TransactionKind.credit_pack,
                refunded_usd=Decimal(str(message.payload.get("refunded_usd", "0"))),
                balance=await _available(session, user.id),
                url=studio_url(base, "/billing"),
            )
        case EmailKind.balance_low:
            available = await _available(session, user.id)
            if credits.is_unlimited(user) or available >= settings.email_low_balance_credits:
                raise _GoneError("The balance is no longer low.")
            top_up = await _latest_top_up(session, user.id)
            return BalanceLowData(
                balance=available,
                last_top_up=top_up.created_at.date() if top_up else None,
                url=studio_url(base, "/billing"),
            )
    raise _GoneError(f"No email is built for {kind.value} here.")


def _is_enabled_for(user: User, category: EmailCategory) -> bool:
    if category is EmailCategory.studio:
        return user.is_studio_email_enabled
    if category is EmailCategory.credits:
        return user.is_credits_email_enabled
    return True


async def suppression_of(session: AsyncSession, address: str) -> EmailSuppression | None:
    return await session.scalar(
        select(EmailSuppression).where(EmailSuppression.address == normalize_address(address))
    )


async def prepare(
    session: AsyncSession, message: EmailMessage, settings: Settings, now: datetime
) -> Skip | Ready:
    """Whether a taken row may go, and the email it is (read only)."""
    kind = message.kind
    is_test = bool(message.payload.get("is_test"))
    category = message.category
    if not settings.email_enabled:
        return Skip(EmailStatus.skipped, "Email is off (EMAIL_ENABLED=false).")
    if can_turn_off(category) and not is_test and not settings.email_activity_enabled:
        return Skip(EmailStatus.skipped, "Studio and Credits email is off.")
    suppression = await suppression_of(session, message.to_address)
    if suppression is not None and (
        suppression.reason is SuppressionReason.hard_bounce or kind is not EmailKind.account_deleted
    ):
        return Skip(EmailStatus.suppressed, f"The address is suppressed ({suppression.reason}).")
    user = await session.get(User, message.user_id) if message.user_id else None
    is_user_mail = not is_test and kind not in (
        EmailKind.account_deleted,
        EmailKind.admin_digest,
        EmailKind.admin_alert,
    )
    if is_user_mail:
        if user is None:
            return Skip(EmailStatus.skipped, "The user is gone.")
        if user.status is not UserStatus.active:
            return Skip(EmailStatus.skipped, "The account is not active.")
        if not _is_enabled_for(user, category):
            return Skip(EmailStatus.skipped, "Turned off in the user's email settings.")
    try:
        data = await _build_data(session, message, user, settings)
    except _GoneError as gone:
        return Skip(EmailStatus.skipped, str(gone))
    frame, one_click = _frame(settings, category, user.id if user else None, now)
    rendered = render_email(data, frame, subject_prefix=TEST_SUBJECT_PREFIX if is_test else "")
    headers: tuple[tuple[str, str], ...] = ()
    if one_click is not None:
        headers = (
            ("List-Unsubscribe", f"<{one_click}>"),
            ("List-Unsubscribe-Post", "List-Unsubscribe=One-Click"),
        )
    email = OutgoingEmail(
        idempotency_key=str(message.id),
        sender=sender_address(settings, category),
        to=message.to_address,
        reply_to=settings.email_reply_to,
        subject=rendered.subject,
        html=rendered.html,
        text=rendered.text,
        headers=headers,
        tags=(("category", category.value), ("kind", kind.value)),
    )
    return Ready(rendered=rendered, email=email)


# --- The worker's steps --------------------------------------------------------------------


async def take_next(session: AsyncSession, now: datetime) -> EmailMessage | None:
    """The next due row, locked (`SKIP LOCKED`: two workers never take the same one)."""
    return await session.scalar(
        select(EmailMessage)
        .where(EmailMessage.status == EmailStatus.queued, EmailMessage.send_after <= now)
        .order_by(EmailMessage.send_after, EmailMessage.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def clean_error(text: str) -> str:
    """An error as it is stored and logged: secrets redacted, addresses masked."""
    return mask_emails_in(redact(text))[:_ERROR_MAX_CHARS]


async def mark_sent(
    session: AsyncSession, message_id: uuid.UUID, provider_message_id: str, now: datetime
) -> None:
    message = await session.get(EmailMessage, message_id, with_for_update=True)
    if message is None or message.status is not EmailStatus.sending:
        return
    set_email_status(message, EmailStatus.sent)
    message.provider_message_id = provider_message_id
    message.sent_at = now
    message.error = None
    if message.kind is EmailKind.account_deleted:
        message.to_address = mask_email(message.to_address)


async def mark_failed(session: AsyncSession, message_id: uuid.UUID, error: str) -> None:
    message = await session.get(EmailMessage, message_id, with_for_update=True)
    if message is None or message.status is not EmailStatus.sending:
        return
    set_email_status(message, EmailStatus.failed)
    message.error = clean_error(error)


async def recover_stuck(session: AsyncSession, now: datetime) -> int:
    """Rows a worker took and never finished go back to the queue. Sent again, they carry
    the same idempotency key: Resend answers with the first send, never a second email."""
    stuck = await session.scalars(
        select(EmailMessage)
        .where(
            EmailMessage.status == EmailStatus.sending,
            EmailMessage.claimed_at < now - STUCK_SENDING,
        )
        .with_for_update(skip_locked=True)
    )
    count = 0
    for message in stuck:
        set_email_status(message, EmailStatus.queued)
        count += 1
    if count:
        logger.warning("%d stuck emails queued again", count)
    return count


# --- Preferences and unsubscribe -----------------------------------------------------------


@dataclass(frozen=True)
class EmailPreferences:
    is_studio_email_enabled: bool
    is_credits_email_enabled: bool


def preferences_of(user: User) -> EmailPreferences:
    return EmailPreferences(
        is_studio_email_enabled=user.is_studio_email_enabled,
        is_credits_email_enabled=user.is_credits_email_enabled,
    )


def set_preferences(
    user: User, *, is_studio_email_enabled: bool | None, is_credits_email_enabled: bool | None
) -> EmailPreferences:
    if is_studio_email_enabled is not None:
        user.is_studio_email_enabled = is_studio_email_enabled
    if is_credits_email_enabled is not None:
        user.is_credits_email_enabled = is_credits_email_enabled
    return preferences_of(user)


@dataclass(frozen=True)
class UnsubscribeState:
    category: EmailCategory
    is_enabled: bool


_TOKEN_MESSAGES = {
    "invalid": "This unsubscribe link is not valid.",
    "expired": "This unsubscribe link has expired. Change your email settings in the studio.",
}


async def _token_user(
    session: AsyncSession, settings: Settings, token: str, now: datetime, *, for_update: bool
) -> tuple[User, EmailCategory]:
    try:
        parsed = read_token(token_key(settings.session_secret.get_secret_value()), token, now=now)
    except TokenError as error:
        raise InvalidInputError(_TOKEN_MESSAGES[error.reason], {"reason": error.reason}) from None
    user = await session.get(User, parsed.user_id, with_for_update=for_update)
    if user is None or user.status is UserStatus.deleting:
        raise InvalidInputError(_TOKEN_MESSAGES["invalid"], {"reason": "invalid"})
    return user, parsed.category


async def read_unsubscribe(
    session: AsyncSession, settings: Settings, token: str, now: datetime
) -> UnsubscribeState:
    """What the link would turn off (changes nothing: a link scanner may GET it)."""
    user, category = await _token_user(session, settings, token, now, for_update=False)
    return UnsubscribeState(category=category, is_enabled=_is_enabled_for(user, category))


async def apply_unsubscribe(
    session: AsyncSession, settings: Settings, token: str, now: datetime
) -> UnsubscribeState:
    """Turn the token's category off for the token's user (idempotent)."""
    user, category = await _token_user(session, settings, token, now, for_update=True)
    if category is EmailCategory.studio:
        user.is_studio_email_enabled = False
    elif category is EmailCategory.credits:
        user.is_credits_email_enabled = False
    logger.info("Email category %s turned off by its unsubscribe link", category.value)
    return UnsubscribeState(category=category, is_enabled=False)


# --- The Resend webhook (Svix signatures) --------------------------------------------------


def _webhook_key(secret: str) -> bytes | None:
    encoded = secret.removeprefix("whsec_")
    if not encoded:
        return None
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None


def verify_webhook(secret: str, headers: Mapping[str, str], body: bytes, *, now: datetime) -> None:
    """Svix: HMAC-SHA256 of `{id}.{timestamp}.{body}` with the secret's decoded key; the
    header lists `v1,<base64>` signatures (any may match); the timestamp within 5 minutes.
    `InvalidSignatureError` (401) otherwise, and always without a secret."""
    key = _webhook_key(secret)
    message_id = headers.get("svix-id", "")
    timestamp = headers.get("svix-timestamp", "")
    signatures = headers.get("svix-signature", "")
    if key is None or not message_id or not timestamp or not signatures:
        raise InvalidSignatureError("The webhook signature is missing or not valid.")
    try:
        sent_at = int(timestamp)
    except ValueError:
        raise InvalidSignatureError("The webhook signature is missing or not valid.") from None
    if abs(now.timestamp() - sent_at) > WEBHOOK_TOLERANCE_SECONDS:
        raise InvalidSignatureError("The webhook is too old or from the future.")
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    for entry in signatures.split():
        version, _, signature = entry.partition(",")
        if version == "v1" and hmac.compare_digest(signature, expected):
            return
    raise InvalidSignatureError("The webhook signature is missing or not valid.")


async def _suppress(
    session: AsyncSession, address: str, reason: SuppressionReason, event_id: str
) -> None:
    statement = (
        pg_insert(EmailSuppression)
        .values(
            id=uuid.uuid4(),
            address=normalize_address(address),
            reason=reason,
            event_id=event_id,
        )
        .on_conflict_do_nothing(index_elements=[EmailSuppression.address])
    )
    await session.execute(statement)
    logger.warning("Email address %s suppressed (%s)", mask_email(address), reason.value)


async def handle_webhook_event(
    session: AsyncSession, event: Mapping[str, Any], event_id: str
) -> str:
    """A verified event: a permanent bounce or a complaint suppresses the address; anything
    else is only logged. Returns what was done."""
    event_type = str(event.get("type") or "")
    data = event.get("data")
    if not isinstance(data, Mapping):
        return "ignored"
    raw_to = data.get("to")
    recipients = [raw_to] if isinstance(raw_to, str) else list(raw_to or [])
    addresses = [str(address) for address in recipients if isinstance(address, str)]
    if event_type == "email.bounced":
        bounce = data.get("bounce")
        bounce_type = str(bounce.get("type") or "") if isinstance(bounce, Mapping) else ""
        if bounce_type != "Permanent":
            logger.info("Email bounced (%s): not suppressed", bounce_type or "unknown")
            return "logged"
        for address in addresses:
            await _suppress(session, address, SuppressionReason.hard_bounce, event_id)
        return "suppressed"
    if event_type == "email.complained":
        for address in addresses:
            await _suppress(session, address, SuppressionReason.complaint, event_id)
        return "suppressed"
    logger.info("Resend event %s", event_type or "without a type")
    return "logged"


# --- The admin panel -----------------------------------------------------------------------


@dataclass(frozen=True)
class TemplateInfo:
    kind: EmailKind
    category: EmailCategory
    pill: str
    sender: str
    can_turn_off: bool


def templates(settings: Settings) -> list[TemplateInfo]:
    return [
        TemplateInfo(
            kind=kind,
            category=category_of(kind),
            pill=pill_of(kind),
            sender=sender_address(settings, category_of(kind)),
            can_turn_off=can_turn_off(category_of(kind)),
        )
        for kind in EmailKind
    ]


def preview(settings: Settings, kind: EmailKind, admin: User, now: datetime) -> RenderedEmail:
    """The canvas's sample of a kind, in the frame it is sent in."""
    base = settings.public_base_url.rstrip("/")
    frame, _ = _frame(settings, category_of(kind), admin.id, now)
    data = sample_data(kind, studio_url=studio_url(base), admin_url=settings.admin_public_base_url)
    return render_email(data, frame)


@dataclass(frozen=True)
class EmailLogPage:
    items: list[EmailMessage]
    total: int
    page: int
    page_size: int


async def email_log(
    session: AsyncSession,
    *,
    kind: EmailKind | None,
    status: EmailStatus | None,
    page: int,
    page_size: int = LOG_PAGE_SIZE,
) -> EmailLogPage:
    filters = []
    if kind is not None:
        filters.append(EmailMessage.kind == kind)
    if status is not None:
        filters.append(EmailMessage.status == status)
    total = await session.scalar(select(func.count()).select_from(EmailMessage).where(*filters))
    items = await session.scalars(
        select(EmailMessage)
        .where(*filters)
        .order_by(EmailMessage.created_at.desc(), EmailMessage.id.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
    )
    return EmailLogPage(items=list(items), total=int(total or 0), page=page, page_size=page_size)


def parse_kind(value: str) -> EmailKind:
    try:
        return EmailKind(value)
    except ValueError:
        raise NotFoundError("No such email.", {"kind": value}) from None
