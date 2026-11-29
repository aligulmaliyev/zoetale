"""M38: the admin panel (CLAUDE.md §5 "Admin panel").

Admin routes never act as a user (`ownership.acting_as` is not set): every query here reads
across users on purpose and never goes through the owner-scoped loaders. Every change is
written to `admin_audit_log` in the same transaction.
"""

import asyncio
import csv
import io
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, cast, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Date

from app.config import Settings
from app.db.enums import (
    ApiKeyStatus,
    CostKind,
    JobStatus,
    JobType,
    UserStatus,
    WaitlistStatus,
)
from app.db.models.access_grant import AccessGrant
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.asset import RenderAsset
from app.db.models.billing import Plan
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.user import User, UserSession
from app.db.models.user_api_key import UserApiKey
from app.db.models.user_storage_usage import UserStorageUsage
from app.db.models.waitlist_request import WaitlistRequest
from app.errors import InvalidTransitionError, NotFoundError
from app.schemas.admin import (
    AccessGrantRead,
    AdminJobRead,
    AdminOverview,
    AdminProjectRead,
    AdminSceneRead,
    AdminUserDetail,
    AdminUserList,
    AdminUserRow,
    AdminUserUpdate,
    AuditEntryRead,
    CostList,
    CostRow,
    DailyCost,
    DiskRead,
    EngineStatus,
    JobProvider,
    JobState,
    KindSpend,
    SpendLine,
    VideoCost,
    WaitlistRead,
)
from app.security.redaction import redact
from app.services import job_cancel, storage_usage
from app.services.auth_service import normalize_email
from app.services.disk_usage import directory_bytes, disk_level, read_disk_usage
from app.services.entitlements import FREE_PLAN_CODE, DefaultLimits, entitlements
from app.services.generation_access import PLATFORM_ENGINE_PAYLOAD_KEY, PROVIDER_JOB_TYPES
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.storage.local import TMP_DIR_NAME, LocalStorage

USERS_PAGE = 50
COSTS_PAGE = 200
JOBS_LIMIT = 200
AUDIT_LIMIT = 200
_ERROR_MAX_CHARS = 300
_ZERO = Decimal("0")

_CLIP_JOB_TYPES = (JobType.generate_clip, JobType.generate_ambience)
_SPEECH_JOB_TYPES = (JobType.generate_audio, JobType.generate_line_audio)
_IS_PLATFORM = Job.payload[PLATFORM_ENGINE_PAYLOAD_KEY].as_boolean().is_(True)
_NOT_PLATFORM = or_(
    Job.payload[PLATFORM_ENGINE_PAYLOAD_KEY].as_boolean().is_(None),
    Job.payload[PLATFORM_ENGINE_PAYLOAD_KEY].as_boolean().is_(False),
)


def _now() -> datetime:
    return datetime.now(UTC)


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _day_start(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


# --- Audit ---------------------------------------------------------------------------------------


def audit(
    session: AsyncSession,
    actor: User,
    action: str,
    *,
    target_type: str,
    target_id: object,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """Record an admin action; the caller commits it with the action."""
    session.add(
        AdminAuditEntry(
            actor_id=actor.id,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            before=before,
            after=after,
        )
    )


async def audit_log(session: AsyncSession, *, limit: int = AUDIT_LIMIT) -> list[AuditEntryRead]:
    rows = await session.execute(
        select(AdminAuditEntry, User.email)
        .outerjoin(User, User.id == AdminAuditEntry.actor_id)
        .order_by(AdminAuditEntry.created_at.desc(), AdminAuditEntry.id)
        .limit(limit)
    )
    return [
        AuditEntryRead(
            id=entry.id,
            created_at=entry.created_at,
            actor_id=entry.actor_id,
            actor_email=email,
            action=entry.action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            before=entry.before,
            after=entry.after,
        )
        for entry, email in rows.all()
    ]


# --- Job providers -------------------------------------------------------------------------------


def job_provider(job: Job) -> JobProvider:
    """Which engine pays for the job (the Jobs page's filter)."""
    is_platform = bool(job.payload.get(PLATFORM_ENGINE_PAYLOAD_KEY))
    if is_platform and job.job_type in _CLIP_JOB_TYPES:
        provider = str(job.payload.get("provider", ""))
        return "elevenlabs" if provider.startswith("elevenlabs") else "runpod"
    if is_platform and job.job_type in _SPEECH_JOB_TYPES:
        return "elevenlabs"
    if job.job_type in PROVIDER_JOB_TYPES:
        return "gemini"
    return "free"


def _provider_filter(provider: JobProvider) -> Any:
    sound_by_elevenlabs = and_(
        Job.job_type == JobType.generate_ambience,
        Job.payload["provider"].astext.like("elevenlabs%"),
    )
    if provider == "runpod":
        return and_(_IS_PLATFORM, Job.job_type.in_(_CLIP_JOB_TYPES), ~sound_by_elevenlabs)
    if provider == "elevenlabs":
        return and_(_IS_PLATFORM, or_(Job.job_type.in_(_SPEECH_JOB_TYPES), sound_by_elevenlabs))
    if provider == "gemini":
        return and_(Job.job_type.in_(PROVIDER_JOB_TYPES), _NOT_PLATFORM)
    return and_(~Job.job_type.in_(PROVIDER_JOB_TYPES), _NOT_PLATFORM)


# --- Overview ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Engine:
    engine: str
    label: str
    is_configured: bool
    setting: str
    job_filter: Any


def _engines(settings: Settings) -> list[_Engine]:
    runpod = bool(settings.runpod_api_key.get_secret_value())
    gemini_jobs = and_(Job.job_type.in_(PROVIDER_JOB_TYPES), _NOT_PLATFORM)
    return [
        _Engine(
            "runpod_wan",
            "RunPod · Wan 2.2",
            runpod and bool(settings.runpod_endpoint_wan_i2v),
            f"VIDEO_PROVIDER={settings.video_provider}",
            and_(_IS_PLATFORM, Job.job_type == JobType.generate_clip),
        ),
        _Engine(
            "runpod_talking_head",
            "RunPod · lip-sync",
            runpod and bool(settings.runpod_endpoint_talking_head),
            "RUNPOD_ENDPOINT_TALKING_HEAD",
            and_(_IS_PLATFORM, Job.job_type == JobType.generate_clip),
        ),
        _Engine(
            "gemini_text",
            "Gemini · text",
            settings.text_provider == "gemini",
            f"TEXT_PROVIDER={settings.text_provider}",
            and_(gemini_jobs, ~Job.job_type.in_((JobType.generate_image, *_SPEECH_JOB_TYPES))),
        ),
        _Engine(
            "gemini_image",
            "Gemini · image",
            settings.image_provider == "gemini",
            f"IMAGE_PROVIDER={settings.image_provider}",
            Job.job_type.in_(
                (
                    JobType.generate_image,
                    JobType.generate_character_design,
                    JobType.generate_thumbnail,
                )
            ),
        ),
        _Engine(
            "gemini_tts",
            "Gemini · speech",
            settings.tts_provider == "gemini",
            f"TTS_PROVIDER={settings.tts_provider}",
            and_(Job.job_type.in_(_SPEECH_JOB_TYPES), _NOT_PLATFORM),
        ),
        _Engine(
            "elevenlabs",
            "ElevenLabs · speech and sound",
            settings.elevenlabs_engine == "elevenlabs"
            and bool(settings.elevenlabs_api_key.get_secret_value()),
            f"ELEVENLABS_ENGINE={settings.elevenlabs_engine}, "
            f"AMBIENCE_PROVIDER={settings.ambience_provider}",
            _provider_filter("elevenlabs"),
        ),
    ]


async def _spend_lines(session: AsyncSession, since: datetime) -> list[SpendLine]:
    rows = await session.execute(
        select(GenerationCost.provider, GenerationCost.kind, func.sum(GenerationCost.cost_usd))
        .where(GenerationCost.created_at >= since)
        .group_by(GenerationCost.provider, GenerationCost.kind)
        .order_by(GenerationCost.provider, GenerationCost.kind)
    )
    return [
        SpendLine(provider=provider, kind=kind, cost_usd=total or _ZERO)
        for provider, kind, total in rows.all()
    ]


async def _count(session: AsyncSession, statement: Select[int]) -> int:
    return int(await session.scalar(statement) or 0)


async def engine_statuses(session: AsyncSession, settings: Settings) -> list[EngineStatus]:
    """Every engine: set up or not, and its newest failure of the last 7 days."""
    week_ago = _now() - timedelta(days=7)
    engines = []
    for engine in _engines(settings):
        failed = (
            await session.execute(
                select(Job.error_message, Job.finished_at)
                .where(
                    engine.job_filter,
                    Job.status == JobStatus.failed,
                    Job.finished_at >= week_ago,
                    Job.error_message.is_not(None),
                )
                .order_by(Job.finished_at.desc())
                .limit(1)
            )
        ).first()
        engines.append(
            EngineStatus(
                engine=engine.engine,
                label=engine.label,
                is_configured=engine.is_configured,
                setting=engine.setting,
                last_error=redact(failed[0] or "")[:_ERROR_MAX_CHARS] if failed else None,
                last_error_at=failed[1] if failed else None,
            )
        )
    return engines


async def disk_summary(session: AsyncSession, settings: Settings) -> DiskRead:
    """M49 (A): the storage disk now (never cached: the admin asked), the size of `tmp/`,
    and the database's size."""
    usage = await asyncio.to_thread(read_disk_usage, settings.storage_root)
    tmp_bytes = await asyncio.to_thread(directory_bytes, settings.storage_root / TMP_DIR_NAME)
    database_bytes = int(
        await session.scalar(text("SELECT pg_database_size(current_database())")) or 0
    )
    return DiskRead(
        total_bytes=usage.total_bytes,
        used_bytes=usage.used_bytes,
        free_bytes=usage.free_bytes,
        used_percent=round(usage.used_percent, 1),
        level=disk_level(
            usage.used_percent,
            warn_percent=settings.disk_warn_percent,
            critical_percent=settings.disk_critical_percent,
        ).value,
        warn_percent=settings.disk_warn_percent,
        critical_percent=settings.disk_critical_percent,
        tmp_bytes=tmp_bytes,
        database_bytes=database_bytes,
        media_storage=settings.media_storage,
    )


async def overview(session: AsyncSession, settings: Settings) -> AdminOverview:
    now = _now()
    week_ago = now - timedelta(days=7)
    seen_recently = select(UserSession.user_id).where(UserSession.last_seen_at >= week_ago)
    renders = select(func.count()).where(
        Job.job_type == JobType.render_video, Job.status == JobStatus.succeeded
    )
    spend_today = await _spend_lines(session, _day_start(now))
    spend_month = await _spend_lines(session, _month_start(now))
    engines = await engine_statuses(session, settings)
    return AdminOverview(
        users_total=await _count(
            session, select(func.count()).select_from(User).where(User.email.is_not(None))
        ),
        users_active_7_days=await _count(
            session,
            select(func.count())
            .select_from(User)
            .where(or_(User.last_login_at >= week_ago, User.id.in_(seen_recently))),
        ),
        renders_7_days=await _count(session, renders.where(Job.finished_at >= week_ago)),
        renders_30_days=await _count(
            session, renders.where(Job.finished_at >= now - timedelta(days=30))
        ),
        spend_today=spend_today,
        spend_today_usd=sum((line.cost_usd for line in spend_today), _ZERO),
        spend_month=spend_month,
        spend_month_usd=sum((line.cost_usd for line in spend_month), _ZERO),
        credit_cost_usd=settings.credit_cost_usd,
        disk=await disk_summary(session, settings),
        jobs_queued=await _count(
            session, select(func.count()).where(Job.status == JobStatus.queued)
        ),
        jobs_running=await _count(
            session, select(func.count()).where(Job.status == JobStatus.running)
        ),
        jobs_failed_24_hours=await _count(
            session,
            select(func.count()).where(
                Job.status == JobStatus.failed, Job.finished_at >= now - timedelta(hours=24)
            ),
        ),
        waitlist_pending=await _count(
            session,
            select(func.count())
            .select_from(WaitlistRequest)
            .where(WaitlistRequest.status == WaitlistStatus.pending),
        ),
        engines=engines,
    )


# --- Users ---------------------------------------------------------------------------------------


async def _spend_by_owner(
    session: AsyncSession, user_ids: Sequence[uuid.UUID], since: datetime | None
) -> dict[uuid.UUID, Decimal]:
    statement = (
        select(GenerationCost.owner_id, func.sum(GenerationCost.cost_usd))
        .where(GenerationCost.owner_id.in_(user_ids))
        .group_by(GenerationCost.owner_id)
    )
    if since is not None:
        statement = statement.where(GenerationCost.created_at >= since)
    return {owner: total or _ZERO for owner, total in (await session.execute(statement)).all()}


async def _counts_by_owner(
    session: AsyncSession, statement: Select[uuid.UUID, int]
) -> dict[uuid.UUID, int]:
    return {owner: int(count) for owner, count in (await session.execute(statement)).all()}


async def _rows(session: AsyncSession, users: Sequence[User]) -> list[AdminUserRow]:
    ids = [user.id for user in users]
    if not ids:
        return []
    month = await _spend_by_owner(session, ids, _month_start(_now()))
    total = await _spend_by_owner(session, ids, None)
    projects = await _counts_by_owner(
        session,
        select(Project.owner_id, func.count())
        .where(Project.owner_id.in_(ids))
        .group_by(Project.owner_id),
    )
    series = await _counts_by_owner(
        session,
        select(Series.owner_id, func.count())
        .where(Series.owner_id.in_(ids), Series.is_library.is_(False))
        .group_by(Series.owner_id),
    )
    active = await _counts_by_owner(
        session,
        select(Job.owner_id, func.count())
        .where(Job.owner_id.in_(ids), Job.status.in_(ACTIVE_JOB_STATUSES))
        .group_by(Job.owner_id),
    )
    keyed = set(
        await session.scalars(
            select(UserApiKey.user_id).where(
                UserApiKey.user_id.in_(ids), UserApiKey.status == ApiKeyStatus.active
            )
        )
    )
    usage_rows = await session.execute(
        select(UserStorageUsage.user_id, UserStorageUsage.bytes).where(
            UserStorageUsage.user_id.in_(ids)
        )
    )
    used = {user_id: size for user_id, size in usage_rows.all()}
    plan_ids = {user.plan_id for user in users} - {None}
    plan_codes = (
        dict((await session.execute(select(Plan.id, Plan.code).where(Plan.id.in_(plan_ids)))).all())
        if plan_ids
        else {}
    )
    return [
        AdminUserRow(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            status=user.status,
            created_at=user.created_at,
            last_login_at=user.last_login_at,
            has_api_key=user.id in keyed,
            spend_month_usd=month.get(user.id, _ZERO),
            spend_total_usd=total.get(user.id, _ZERO),
            project_count=projects.get(user.id, 0),
            series_count=series.get(user.id, 0),
            active_jobs=active.get(user.id, 0),
            job_concurrency=user.job_concurrency,
            video_concurrency=user.video_concurrency,
            storage_quota_bytes=user.storage_quota_bytes,
            storage_used_bytes=used.get(user.id),
            plan_code=plan_codes.get(user.plan_id, FREE_PLAN_CODE)
            if user.plan_id
            else FREE_PLAN_CODE,
            tags=list(user.tags or []),
            credits=user.credits_monthly + user.credits_lasting,
        )
        for user in users
    ]


@dataclass(frozen=True)
class UserFilter:
    """M43 B5: the users list's filters (every one optional)."""

    query: str = ""
    plan_code: str | None = None
    status: UserStatus | None = None
    tag: str | None = None
    credits_below: int | None = None
    spent_over_usd: Decimal | None = None
    signed_up_from: date | None = None
    signed_up_to: date | None = None


def _users_statement(user_filter: UserFilter) -> Select[User]:
    statement = select(User)
    if user_filter.query.strip():
        pattern = f"%{user_filter.query.strip().lower()}%"
        statement = statement.where(
            or_(func.lower(User.email).like(pattern), func.lower(User.display_name).like(pattern))
        )
    if user_filter.plan_code:
        if user_filter.plan_code == FREE_PLAN_CODE:
            statement = statement.where(
                or_(
                    User.plan_id.is_(None),
                    User.plan_id.in_(select(Plan.id).where(Plan.code == FREE_PLAN_CODE)),
                )
            )
        else:
            statement = statement.where(
                User.plan_id.in_(select(Plan.id).where(Plan.code == user_filter.plan_code))
            )
    if user_filter.status is not None:
        statement = statement.where(User.status == user_filter.status)
    if user_filter.tag:
        statement = statement.where(User.tags.contains([user_filter.tag]))
    if user_filter.credits_below is not None:
        statement = statement.where(
            User.credits_monthly + User.credits_lasting < user_filter.credits_below
        )
    if user_filter.spent_over_usd is not None:
        spent = (
            select(func.coalesce(func.sum(GenerationCost.cost_usd), 0))
            .where(GenerationCost.owner_id == User.id)
            .correlate(User)
            .scalar_subquery()
        )
        statement = statement.where(spent > user_filter.spent_over_usd)
    if user_filter.signed_up_from is not None:
        statement = statement.where(cast(User.created_at, Date) >= user_filter.signed_up_from)
    if user_filter.signed_up_to is not None:
        statement = statement.where(cast(User.created_at, Date) <= user_filter.signed_up_to)
    return statement


async def list_users(
    session: AsyncSession, *, query: str = "", offset: int, user_filter: UserFilter | None = None
) -> AdminUserList:
    statement = _users_statement(user_filter or UserFilter(query=query))
    total = await _count(session, select(func.count()).select_from(statement.subquery()))
    users = list(
        await session.scalars(
            statement.order_by(User.created_at.desc(), User.id).offset(offset).limit(USERS_PAGE)
        )
    )
    return AdminUserList(
        users=await _rows(session, users), total=total, offset=offset, limit=USERS_PAGE
    )


async def _get_user(session: AsyncSession, user_id: uuid.UUID, *, for_update: bool = False) -> User:
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    if for_update:
        statement = statement.with_for_update()
    user = await session.scalar(statement)
    if user is None:
        raise NotFoundError("User not found.", {"user_id": str(user_id)})
    return user


async def _spend_by_kind(
    session: AsyncSession, user_id: uuid.UUID, since: datetime | None
) -> list[KindSpend]:
    statement = (
        select(GenerationCost.kind, func.sum(GenerationCost.cost_usd))
        .where(GenerationCost.owner_id == user_id)
        .group_by(GenerationCost.kind)
        .order_by(GenerationCost.kind)
    )
    if since is not None:
        statement = statement.where(GenerationCost.created_at >= since)
    return [
        KindSpend(kind=kind, cost_usd=total or _ZERO)
        for kind, total in (await session.execute(statement)).all()
    ]


async def user_detail(
    session: AsyncSession, user_id: uuid.UUID, actor: User, defaults: DefaultLimits
) -> AdminUserDetail:
    user = await _get_user(session, user_id)
    (row,) = await _rows(session, [user])
    limits = await entitlements(session, user, defaults)
    usage = await session.get(UserStorageUsage, user.id, populate_existing=True)
    return AdminUserDetail(
        **row.model_dump(),
        spend_month_by_kind=await _spend_by_kind(session, user.id, _month_start(_now())),
        spend_total_by_kind=await _spend_by_kind(session, user.id, None),
        session_count=await _count(
            session, select(func.count()).where(UserSession.user_id == user.id)
        ),
        is_self=user.id == actor.id,
        effective_job_concurrency=limits.job_concurrency,
        effective_video_concurrency=limits.video_concurrency,
        effective_storage_quota_bytes=limits.storage_quota_bytes,
        storage_reconciled_at=usage.reconciled_at if usage is not None else None,
        storage_is_stale=usage.is_stale if usage is not None else True,
    )


_LIMIT_FIELDS = ("job_concurrency", "video_concurrency", "storage_quota_bytes")


async def reconcile_storage(
    session: AsyncSession,
    user_id: uuid.UUID,
    actor: User,
    defaults: DefaultLimits,
    *,
    storage: LocalStorage,
) -> AdminUserDetail:
    """Count the user's files again now (changes nothing but the count); audited."""
    user = await _get_user(session, user_id)
    before = await session.scalar(
        select(UserStorageUsage.bytes).where(UserStorageUsage.user_id == user.id)
    )
    used = await storage_usage.reconcile(session, storage, user.id)
    audit(
        session,
        actor,
        "storage.reconciled",
        target_type="user",
        target_id=user.id,
        before={"bytes": before},
        after={"bytes": used},
    )
    await session.commit()
    return await user_detail(session, user.id, actor, defaults)


async def update_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    changes: AdminUserUpdate,
    actor: User,
    defaults: DefaultLimits,
) -> AdminUserDetail:
    """Enable or disable a user, change their role or (M38 D) their limits (an explicit
    null: the default); commits with the audit entries. An
    admin cannot disable or demote themselves (409). Disabling ends every session of the
    user at once (their queued jobs then wait, never claimed while disabled)."""
    user = await _get_user(session, user_id, for_update=True)
    if user.status is UserStatus.deleting:
        raise InvalidTransitionError("This account is being deleted.")
    is_self = user.id == actor.id
    if changes.status is not None and changes.status is not user.status:
        if is_self:
            raise InvalidTransitionError("You cannot disable your own account.")
        audit(
            session,
            actor,
            "user.status",
            target_type="user",
            target_id=user.id,
            before={"status": user.status.value},
            after={"status": changes.status.value},
        )
        user.status = changes.status
        if changes.status is UserStatus.disabled:
            await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    if changes.role is not None and changes.role is not user.role:
        if is_self:
            raise InvalidTransitionError("You cannot change your own role.")
        audit(
            session,
            actor,
            "user.role",
            target_type="user",
            target_id=user.id,
            before={"role": user.role.value},
            after={"role": changes.role.value},
        )
        user.role = changes.role
    before = {name: getattr(user, name) for name in _LIMIT_FIELDS}
    after = {
        name: getattr(changes, name) if name in changes.model_fields_set else before[name]
        for name in _LIMIT_FIELDS
    }
    if after != before:
        audit(
            session,
            actor,
            "user.limits",
            target_type="user",
            target_id=user.id,
            before=before,
            after=after,
        )
        for name, value in after.items():
            setattr(user, name, value)
    await session.commit()
    return await user_detail(session, user.id, actor, defaults)


async def end_sessions(session: AsyncSession, user_id: uuid.UUID, actor: User) -> int:
    """End every session of the user (app and admin); commits. Returns how many ended."""
    user = await _get_user(session, user_id)
    result = await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    ended = int(getattr(result, "rowcount", 0) or 0)
    audit(
        session,
        actor,
        "user.sessions_ended",
        target_type="user",
        target_id=user.id,
        after={"sessions": ended},
    )
    await session.commit()
    return ended


# --- Access --------------------------------------------------------------------------------------


async def is_granted(session: AsyncSession, email: str) -> bool:
    found = await session.scalar(
        select(AccessGrant.id).where(AccessGrant.email == normalize_email(email))
    )
    return found is not None


async def list_grants(session: AsyncSession) -> list[AccessGrantRead]:
    inviter = User.__table__.alias("inviter")
    signed_in = select(User.id).where(User.email == AccessGrant.email).exists()
    rows = await session.execute(
        select(AccessGrant, inviter.c.email, signed_in)
        .outerjoin(inviter, inviter.c.id == AccessGrant.invited_by)
        .order_by(AccessGrant.created_at.desc(), AccessGrant.id)
    )
    return [
        AccessGrantRead(
            id=grant.id,
            email=grant.email,
            note=grant.note,
            invited_by_email=inviter_email,
            created_at=grant.created_at,
            has_signed_in=bool(has_signed_in),
        )
        for grant, inviter_email, has_signed_in in rows.all()
    ]


async def _add_grant(session: AsyncSession, email: str, note: str, actor: User) -> AccessGrant:
    email = normalize_email(email)
    existing = await session.scalar(select(AccessGrant).where(AccessGrant.email == email))
    if existing is not None:
        return existing
    grant = AccessGrant(email=email, note=note.strip(), invited_by=actor.id)
    session.add(grant)
    await session.flush()
    audit(
        session,
        actor,
        "access.granted",
        target_type="access_grant",
        target_id=grant.id,
        after={"email": email, "note": grant.note},
    )
    return grant


async def add_grant(session: AsyncSession, email: str, note: str, actor: User) -> None:
    """Let an email sign in (idempotent); commits."""
    await _add_grant(session, email, note, actor)
    await session.commit()


async def remove_grant(session: AsyncSession, grant_id: uuid.UUID, actor: User) -> None:
    """Block later sign-ins of the email; commits. Sessions and the account stay."""
    grant = await session.get(AccessGrant, grant_id)
    if grant is None:
        raise NotFoundError("Access grant not found.", {"grant_id": str(grant_id)})
    audit(
        session,
        actor,
        "access.revoked",
        target_type="access_grant",
        target_id=grant.id,
        before={"email": grant.email, "note": grant.note},
    )
    await session.delete(grant)
    await session.commit()


async def list_waitlist(session: AsyncSession, status: WaitlistStatus | None) -> list[WaitlistRead]:
    has_access = select(AccessGrant.id).where(AccessGrant.email == WaitlistRequest.email).exists()
    statement = select(WaitlistRequest, has_access).order_by(
        WaitlistRequest.created_at.desc(), WaitlistRequest.id
    )
    if status is not None:
        statement = statement.where(WaitlistRequest.status == status)
    rows = await session.execute(statement.limit(500))
    return [
        WaitlistRead(
            id=request.id,
            name=request.name,
            email=request.email,
            wants=request.wants,
            company=request.company,
            locale=request.locale,
            status=request.status,
            created_at=request.created_at,
            has_access=bool(granted),
            source={key: str(value) for key, value in (request.source or {}).items() if value},
        )
        for request, granted in rows.all()
    ]


async def decide_waitlist(
    session: AsyncSession, request_id: uuid.UUID, *, approve: bool, actor: User
) -> None:
    """Approve (an access grant for the email) or dismiss a request; commits."""
    request = await session.scalar(
        select(WaitlistRequest).where(WaitlistRequest.id == request_id).with_for_update()
    )
    if request is None:
        raise NotFoundError("Request not found.", {"request_id": str(request_id)})
    new_status = WaitlistStatus.approved if approve else WaitlistStatus.dismissed
    if request.status is new_status:
        return
    if approve:
        await _add_grant(session, request.email, "From the waitlist", actor)
    audit(
        session,
        actor,
        "waitlist.approved" if approve else "waitlist.dismissed",
        target_type="waitlist_request",
        target_id=request.id,
        before={"status": request.status.value},
        after={"status": new_status.value, "email": request.email},
    )
    request.status = new_status
    await session.commit()


# --- Jobs ----------------------------------------------------------------------------------------


async def _job_reads(session: AsyncSession, jobs: Sequence[Job]) -> list[AdminJobRead]:
    owner_ids = {job.owner_id for job in jobs}
    project_ids = {job.project_id for job in jobs if job.project_id is not None}
    emails = dict(
        (await session.execute(select(User.id, User.email).where(User.id.in_(owner_ids)))).all()
    )
    titles = dict(
        (
            await session.execute(
                select(Project.id, Project.title).where(Project.id.in_(project_ids))
            )
        ).all()
    )
    return [
        AdminJobRead(
            id=job.id,
            job_type=job.job_type,
            status=job.status,
            provider=job_provider(job),
            owner_id=job.owner_id,
            owner_email=emails.get(job.owner_id),
            project_id=job.project_id,
            project_title=titles.get(job.project_id) if job.project_id else None,
            series_id=job.series_id,
            error_message=redact(job.error_message) if job.error_message else None,
            attempts=job.attempts,
            wait_count=job.wait_count,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            estimated_cost_usd=job.estimated_cost_usd,
            can_cancel=job.status is JobStatus.queued,
        )
        for job in jobs
    ]


async def list_jobs(
    session: AsyncSession,
    *,
    state: JobState,
    job_type: JobType | None,
    provider: JobProvider | None,
    user_id: uuid.UUID | None,
) -> list[AdminJobRead]:
    statement = select(Job)
    if state == "active":
        statement = statement.where(Job.status.in_(ACTIVE_JOB_STATUSES))
    elif state == "failed":
        statement = statement.where(
            Job.status == JobStatus.failed, Job.finished_at >= _now() - timedelta(days=30)
        )
    if job_type is not None:
        statement = statement.where(Job.job_type == job_type)
    if provider is not None:
        statement = statement.where(_provider_filter(provider))
    if user_id is not None:
        statement = statement.where(Job.owner_id == user_id)
    order = (
        (Job.created_at.desc(),)
        if state != "failed"
        else (Job.finished_at.desc().nulls_last(), Job.created_at.desc())
    )
    jobs = list(await session.scalars(statement.order_by(*order, Job.id).limit(JOBS_LIMIT)))
    return await _job_reads(session, jobs)


async def cancel_job(session: AsyncSession, job_id: uuid.UUID, actor: User) -> AdminJobRead:
    """Cancel any user's queued job with the M36 rules (409 while it runs); commits with
    its audit entry."""
    job = await job_cancel.cancel_queued_job(
        session,
        job_id,
        before_commit=lambda job: audit(
            session,
            actor,
            "job.cancelled",
            target_type="job",
            target_id=job.id,
            before={"status": "queued", "owner_id": str(job.owner_id)},
            after={"job_type": job.job_type.value},
        ),
    )
    (read,) = await _job_reads(session, [job])
    return read


# --- A project, read-only ------------------------------------------------------------------------


async def project_view(session: AsyncSession, project_id: uuid.UUID) -> AdminProjectRead:
    project = await session.scalar(
        select(Project).where(Project.id == project_id).execution_options(populate_existing=True)
    )
    if project is None:
        raise NotFoundError("Project not found.", {"project_id": str(project_id)})
    owner_email = await session.scalar(select(User.email).where(User.id == project.owner_id))
    spend = await session.scalar(
        select(func.sum(GenerationCost.cost_usd)).where(GenerationCost.project_id == project.id)
    )
    jobs = list(
        await session.scalars(
            select(Job)
            .where(Job.project_id == project.id)
            .order_by(Job.created_at.desc(), Job.id)
            .limit(50)
        )
    )
    render = project.current_render
    return AdminProjectRead(
        id=project.id,
        title=project.title,
        format=project.format,
        stage=project.stage,
        owner_id=project.owner_id,
        owner_email=owner_email,
        series_id=project.series_id,
        series_title=project.series.title if project.series is not None else None,
        created_at=project.created_at,
        spend_usd=spend or _ZERO,
        scenes=[
            AdminSceneRead(
                id=scene.id,
                position=scene.position,
                script_status=scene.script_status.value,
                image_status=scene.current_image.status.value if scene.current_image else None,
                audio_status=scene.current_audio.status.value if scene.current_audio else None,
                clip_status=scene.current_clip.status.value if scene.current_clip else None,
                clip_provider=scene.current_clip.provider.value if scene.current_clip else None,
            )
            for scene in project.scenes
        ],
        render_status=render.status.value if render is not None else None,
        jobs=await _job_reads(session, jobs),
    )


# --- Costs ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CostFilter:
    provider: str | None = None
    kind: CostKind | None = None
    user_id: uuid.UUID | None = None
    date_from: date | None = None
    date_to: date | None = None

    def apply[*Ts](self, statement: Select[*Ts]) -> Select[*Ts]:
        if self.provider:
            statement = statement.where(GenerationCost.provider == self.provider)
        if self.kind is not None:
            statement = statement.where(GenerationCost.kind == self.kind)
        if self.user_id is not None:
            statement = statement.where(GenerationCost.owner_id == self.user_id)
        if self.date_from is not None:
            statement = statement.where(
                GenerationCost.created_at
                >= datetime.combine(self.date_from, datetime.min.time(), UTC)
            )
        if self.date_to is not None:
            statement = statement.where(
                GenerationCost.created_at
                < datetime.combine(self.date_to + timedelta(days=1), datetime.min.time(), UTC)
            )
        return statement


def _cost_rows_statement(cost_filter: CostFilter) -> Select[GenerationCost, str | None, str]:
    return cost_filter.apply(
        select(GenerationCost, User.email, Project.title)
        .outerjoin(User, User.id == GenerationCost.owner_id)
        .outerjoin(Project, Project.id == GenerationCost.project_id)
    ).order_by(GenerationCost.created_at.desc(), GenerationCost.id)


def _cost_row(cost: GenerationCost, email: str | None, title: str | None) -> CostRow:
    return CostRow(
        id=cost.id,
        created_at=cost.created_at,
        owner_id=cost.owner_id,
        owner_email=email,
        project_id=cost.project_id,
        project_title=title,
        job_id=cost.job_id,
        kind=cost.kind,
        provider=cost.provider,
        model=cost.model,
        units=cost.units,
        cost_usd=cost.cost_usd,
    )


async def list_costs(session: AsyncSession, cost_filter: CostFilter, *, offset: int) -> CostList:
    base = cost_filter.apply(select(GenerationCost.id, GenerationCost.cost_usd))
    total = await _count(session, select(func.count()).select_from(base.subquery()))
    total_usd = await session.scalar(cost_filter.apply(select(func.sum(GenerationCost.cost_usd))))
    day = cast(func.timezone("UTC", GenerationCost.created_at), Date)
    daily = await session.execute(
        cost_filter.apply(select(day, func.sum(GenerationCost.cost_usd)))
        .group_by(day)
        .order_by(day)
    )
    rows = await session.execute(_cost_rows_statement(cost_filter).offset(offset).limit(COSTS_PAGE))
    return CostList(
        rows=[_cost_row(cost, email, title) for cost, email, title in rows.all()],
        total=total,
        offset=offset,
        limit=COSTS_PAGE,
        total_usd=total_usd or _ZERO,
        daily=[DailyCost(day=value, cost_usd=amount or _ZERO) for value, amount in daily.all()],
    )


_CSV_HEADER = (
    "created_at",
    "owner_email",
    "project_id",
    "project_title",
    "job_id",
    "kind",
    "provider",
    "model",
    "cost_usd",
    "units",
)


def csv_cell(value: object) -> str:
    """Spreadsheet-safe: a cell starting with = + - @ is not a formula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


async def costs_csv(session: AsyncSession, cost_filter: CostFilter) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_CSV_HEADER)
    rows = await session.execute(_cost_rows_statement(cost_filter).limit(100_000))
    for cost, email, title in rows.all():
        writer.writerow(
            csv_cell(value)
            for value in (
                cost.created_at.isoformat(),
                email,
                cost.project_id,
                title,
                cost.job_id,
                cost.kind.value,
                cost.provider,
                cost.model,
                cost.cost_usd,
                cost.units,
            )
        )
    return buffer.getvalue()


async def costs_per_video(session: AsyncSession, cost_filter: CostFilter) -> list[VideoCost]:
    """Every project with recorded costs: its total and its costs by kind, most expensive
    first (the numbers `plans/notes/costs.md` reads)."""
    rows = await session.execute(
        cost_filter.apply(
            select(
                GenerationCost.project_id, GenerationCost.kind, func.sum(GenerationCost.cost_usd)
            )
            .where(GenerationCost.project_id.is_not(None))
            .group_by(GenerationCost.project_id, GenerationCost.kind)
        )
    )
    by_project: dict[uuid.UUID, list[KindSpend]] = {}
    for project_id, kind, amount in rows.all():
        if project_id is None:
            continue
        by_project.setdefault(project_id, []).append(KindSpend(kind=kind, cost_usd=amount or _ZERO))
    if not by_project:
        return []
    projects = await session.execute(
        select(Project, User.email, RenderAsset.duration_ms)
        .outerjoin(User, User.id == Project.owner_id)
        .outerjoin(
            RenderAsset,
            and_(RenderAsset.project_id == Project.id, RenderAsset.is_current.is_(True)),
        )
        .where(Project.id.in_(by_project))
    )
    counts = dict(
        (
            await session.execute(
                select(Scene.project_id, func.count(Scene.id))
                .where(Scene.project_id.in_(by_project))
                .group_by(Scene.project_id)
            )
        ).all()
    )
    videos = [
        VideoCost(
            project_id=project.id,
            title=project.title,
            format=project.format,
            stage=project.stage,
            owner_email=email,
            scene_count=int(counts.get(project.id, 0)),
            render_duration_ms=duration,
            cost_usd=sum((item.cost_usd for item in by_project[project.id]), _ZERO),
            by_kind=sorted(by_project[project.id], key=lambda item: item.kind.value),
        )
        for project, email, duration in projects.unique().all()
    ]
    return sorted(videos, key=lambda video: video.cost_usd, reverse=True)


async def users_csv(session: AsyncSession, user_filter: UserFilter) -> str:
    """M43 D5: the filtered users list as CSV (formula-safe)."""
    users = list(
        await session.scalars(
            _users_statement(user_filter).order_by(User.created_at.desc(), User.id).limit(100_000)
        )
    )
    rows: list[AdminUserRow] = []
    for start in range(0, len(users), 500):
        rows.extend(await _rows(session, users[start : start + 500]))
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        (
            "created_at",
            "email",
            "name",
            "role",
            "status",
            "plan",
            "tags",
            "credits",
            "spend_total_usd",
            "projects",
            "series",
            "last_login_at",
        )
    )
    for row in rows:
        writer.writerow(
            csv_cell(value)
            for value in (
                row.created_at.isoformat(),
                row.email,
                row.display_name,
                row.role.value,
                row.status.value,
                row.plan_code,
                " ".join(row.tags),
                row.credits,
                row.spend_total_usd,
                row.project_count,
                row.series_count,
                row.last_login_at.isoformat() if row.last_login_at else "",
            )
        )
    return buffer.getvalue()
