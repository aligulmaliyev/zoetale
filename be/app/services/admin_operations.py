"""M43 B to E: users, product control, and operations in the admin panel
(`plans/milestones/M43/M43-decisions.md`).

Like `admin_service`, nothing here acts as a user. Every change is audited in the same
transaction; a change of a flag, an engine, or maintenance also clears this process's
controls cache (`platform_controls.clear_cache`).
"""

import contextlib
import re
import secrets
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, cast, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.config import Settings
from app.db.enums import (
    AnnouncementAudience,
    ContentStatus,
    EngineName,
    EntitlementKey,
    FeatureKey,
    ImageKind,
    JobStatus,
    JobType,
    ProjectFormat,
    TransactionStatus,
    UserStatus,
    WaitlistStatus,
)
from app.db.models.asset import ImageAsset, RenderAsset
from app.db.models.billing import BillingTransaction, Plan, Subscription
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.platform import (
    AdminUserNote,
    Announcement,
    EngineSwitch,
    FeatureFlag,
    InviteCode,
    PlatformSetting,
    ProviderThrottle,
    SignInEvent,
    WorkerHeartbeat,
)
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.user import User, UserSession
from app.db.models.user_storage_usage import UserStorageUsage
from app.db.models.waitlist_request import WaitlistRequest
from app.error_log import recent as recent_errors
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.providers.object_storage import S3ObjectStorage
from app.schemas.admin_operations import (
    AdminUserProfile,
    AnalyticsRead,
    AnnouncementAdminRead,
    AnnouncementWrite,
    ApproveOldestResult,
    ContentItem,
    ContentRead,
    DayCount,
    EngineSwitchRead,
    EngineSwitchUpdate,
    EntitlementRow,
    ErrorCount,
    FailureCount,
    FeatureFlagRead,
    FeatureFlagUpdate,
    FunnelStep,
    HourBucket,
    InviteCreate,
    InviteRead,
    LabelCount,
    MaintenanceAdminRead,
    MaintenanceWrite,
    OpsHealthRead,
    ProviderRead,
    ProvidersRead,
    QueueDepth,
    SearchHit,
    SearchRead,
    SignInRead,
    SlowJob,
    SpendAlerts,
    StorageUser,
    UserNoteRead,
    UserOverrideRead,
    UserWork,
    WeekCount,
    WorkerRead,
    WorkItem,
)
from app.services import admin_service, credits, platform_controls
from app.services.admin_business import _subscription_rows, checked_entitlements
from app.services.admin_service import audit
from app.services.auth_service import normalize_email
from app.services.entitlements import DefaultLimits, entitlements
from app.services.job_service import PROVIDER_GROUP
from app.services.platform_controls import FEATURE_DEFAULTS, MAINTENANCE_KEY, SPEND_ALERTS_KEY

_ZERO = Decimal(0)
TAG_PATTERN = re.compile(r"^[a-z0-9-]{1,24}$")
MAX_TAGS = 10
FLAGGED_TAG = "flagged"
SIGN_INS_SHOWN = 20
HEARTBEAT_STALE_SECONDS = 60
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_LENGTH = 10
# The entitlement keys whose overrides are M38's own columns.
_COLUMN_KEYS = {
    EntitlementKey.job_concurrency: "job_concurrency",
    EntitlementKey.video_concurrency: "video_concurrency",
    EntitlementKey.storage_quota_bytes: "storage_quota_bytes",
}
_PAID_STATUSES = (
    TransactionStatus.completed,
    TransactionStatus.partially_refunded,
    TransactionStatus.refunded,
)
_ACTIVE_JOBS = (JobStatus.queued, JobStatus.running)


def _now() -> datetime:
    return datetime.now(UTC)


async def _user(session: AsyncSession, user_id: uuid.UUID, *, for_update: bool = False) -> User:
    user = await session.get(
        User, user_id, populate_existing=True, with_for_update=for_update or None
    )
    if user is None:
        raise NotFoundError("User not found.", {"user_id": str(user_id)})
    return user


async def _emails(session: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str | None]:
    wanted = {item for item in ids if item is not None}
    if not wanted:
        return {}
    return dict(
        (await session.execute(select(User.id, User.email).where(User.id.in_(wanted)))).all()
    )


def _email_of(emails: dict[uuid.UUID, str | None], user_id: uuid.UUID | None) -> str | None:
    return emails.get(user_id) if user_id is not None else None


# --- B1. The user's profile ------------------------------------------------------------------


def checked_tags(tags: list[str]) -> list[str]:
    """Pure: lower-case, unique, `[a-z0-9-]{1,24}`, at most 10 (422 otherwise)."""
    cleaned = list(dict.fromkeys(tag.strip().lower() for tag in tags if tag.strip()))
    if len(cleaned) > MAX_TAGS:
        raise InvalidInputError(f"At most {MAX_TAGS} tags.")
    for tag in cleaned:
        if not TAG_PATTERN.match(tag):
            raise InvalidInputError(
                "A tag is 1 to 24 lower-case letters, digits, or hyphens.", {"tag": tag}
            )
    return cleaned


async def profile(
    session: AsyncSession, user_id: uuid.UUID, settings: Settings
) -> AdminUserProfile:
    user = await _user(session, user_id)
    plan_code = await platform_controls.plan_code_of(session, user)
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.user_id == user.id)
        .order_by(Subscription.created_at.desc())
        .limit(1)
    )
    subscription_rows = await _subscription_rows(session, [subscription] if subscription else [])
    balance = await credits.balance(session, user.id, credits.current_pricing())
    revenue = Decimal(
        await session.scalar(
            select(
                func.coalesce(
                    func.sum(BillingTransaction.amount_usd - BillingTransaction.refunded_usd), 0
                )
            ).where(
                BillingTransaction.user_id == user.id,
                BillingTransaction.status.in_(_PAID_STATUSES),
            )
        )
        or 0
    )
    cost = Decimal(
        await session.scalar(
            select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
                GenerationCost.owner_id == user.id
            )
        )
        or 0
    )
    renders = int(
        await session.scalar(
            select(func.count()).where(
                Job.owner_id == user.id,
                Job.job_type == JobType.render_video,
                Job.status == JobStatus.succeeded,
            )
        )
        or 0
    )
    last_seen = await session.scalar(
        select(func.max(UserSession.last_seen_at)).where(UserSession.user_id == user.id)
    )
    last_job = await session.scalar(select(func.max(Job.created_at)).where(Job.owner_id == user.id))
    activity = [moment for moment in (last_seen, last_job, user.last_login_at) if moment]
    sign_ins = await session.scalars(
        select(SignInEvent)
        .where(SignInEvent.user_id == user.id)
        .order_by(SignInEvent.created_at.desc())
        .limit(SIGN_INS_SHOWN)
    )
    notes = list(
        await session.scalars(
            select(AdminUserNote)
            .where(AdminUserNote.user_id == user.id)
            .order_by(AdminUserNote.created_at.desc())
        )
    )
    authors = await _emails(session, {note.author_id for note in notes})
    effective = await entitlements(session, user, DefaultLimits.from_settings(settings))
    rows = []
    for key in EntitlementKey:
        column = _COLUMN_KEYS.get(key)
        override = (
            getattr(user, column) if column else (user.entitlement_overrides or {}).get(key.value)
        )
        rows.append(
            EntitlementRow(
                key=key.value, override=override, effective=getattr(effective, key.value)
            )
        )
    return AdminUserProfile(
        plan_code=plan_code,
        subscription=subscription_rows[0] if subscription_rows else None,
        credits_monthly=balance.monthly,
        credits_lasting=balance.lasting,
        credits_held=balance.held,
        is_unlimited=credits.is_unlimited(user),
        revenue_usd=revenue.quantize(Decimal("0.01")),
        cost_usd=cost.quantize(Decimal("0.0001")),
        margin_usd=(revenue - cost).quantize(Decimal("0.01")),
        render_count=renders,
        last_activity_at=max(activity) if activity else None,
        sign_ins=[
            SignInRead(
                scope=event.scope,
                method=event.method,
                user_agent=event.user_agent,
                country=event.country,
                created_at=event.created_at,
            )
            for event in sign_ins
        ],
        notes=[
            UserNoteRead(
                id=note.id,
                body=note.body,
                author_email=authors.get(note.author_id) if note.author_id else None,
                created_at=note.created_at,
            )
            for note in notes
        ],
        tags=list(user.tags or []),
        entitlements=rows,
    )


async def add_note(session: AsyncSession, user_id: uuid.UUID, body: str, actor: User) -> None:
    user = await _user(session, user_id)
    note = AdminUserNote(user_id=user.id, author_id=actor.id, body=body.strip())
    session.add(note)
    await session.flush()
    audit(
        session,
        actor,
        "user.note_added",
        target_type="user",
        target_id=user.id,
        after={"note_id": str(note.id), "body": note.body},
    )
    await session.commit()


async def delete_note(
    session: AsyncSession, user_id: uuid.UUID, note_id: uuid.UUID, actor: User
) -> None:
    note = await session.get(AdminUserNote, note_id)
    if note is None or note.user_id != user_id:
        raise NotFoundError("Note not found.")
    audit(
        session,
        actor,
        "user.note_deleted",
        target_type="user",
        target_id=user_id,
        before={"note_id": str(note.id), "body": note.body},
    )
    await session.delete(note)
    await session.commit()


async def set_tags(session: AsyncSession, user_id: uuid.UUID, tags: list[str], actor: User) -> None:
    user = await _user(session, user_id, for_update=True)
    new = checked_tags(tags)
    before = list(user.tags or [])
    if new == before:
        return
    user.tags = new
    audit(
        session,
        actor,
        "user.tags",
        target_type="user",
        target_id=user.id,
        before={"tags": before},
        after={"tags": new},
    )
    await session.commit()


async def set_entitlements(
    session: AsyncSession, user_id: uuid.UUID, values: dict[str, Any], actor: User
) -> None:
    """B4: every key at once (null clears it). The M38 limits keep their own columns."""
    user = await _user(session, user_id, for_update=True)
    checked = checked_entitlements(values)
    before = {
        **{key.value: getattr(user, column) for key, column in _COLUMN_KEYS.items()},
        **(user.entitlement_overrides or {}),
    }
    for key, column in _COLUMN_KEYS.items():
        value = checked.get(key)
        if key is not EntitlementKey.storage_quota_bytes and value is not None and value < 1:
            raise InvalidInputError(f"{key.value} must be at least 1.")
        setattr(user, column, value)
    user.entitlement_overrides = {
        key.value: value for key, value in checked.items() if key not in _COLUMN_KEYS
    }
    after = {
        **{key.value: getattr(user, column) for key, column in _COLUMN_KEYS.items()},
        **user.entitlement_overrides,
    }
    audit(
        session,
        actor,
        "user.entitlements",
        target_type="user",
        target_id=user.id,
        before=before,
        after=after,
    )
    await session.commit()


async def user_work(session: AsyncSession, user_id: uuid.UUID, actor: User) -> UserWork:
    """B6: the user's projects and series (read only); every look is audited."""
    user = await _user(session, user_id)
    projects = await session.scalars(
        select(Project).where(Project.owner_id == user.id).order_by(Project.updated_at.desc())
    )
    series = await session.scalars(
        select(Series)
        .where(Series.owner_id == user.id, Series.is_library.is_(False))
        .order_by(Series.updated_at.desc())
    )
    items = [
        WorkItem(
            id=project.id,
            kind="episode" if project.format is ProjectFormat.cartoon else "project",
            title=project.title,
            format=project.format,
            stage=project.stage,
            series_id=project.series_id,
            updated_at=project.updated_at,
        )
        for project in projects
    ] + [
        WorkItem(
            id=item.id,
            kind="series",
            title=item.title,
            format=None,
            stage=None,
            series_id=None,
            updated_at=item.updated_at,
        )
        for item in series
    ]
    items.sort(key=lambda item: item.updated_at, reverse=True)
    audit(session, actor, "user.work_viewed", target_type="user", target_id=user.id)
    await session.commit()
    return UserWork(items=items)


async def flag_user(
    session: AsyncSession, user_id: uuid.UUID, note: str, disable: bool, actor: User
) -> None:
    """D4: tag the user `flagged`, optionally with a note and a disable (never oneself)."""
    user = await _user(session, user_id, for_update=True)
    if disable and user.id == actor.id:
        raise InvalidTransitionError("You cannot disable yourself.", {"reason": "self"})
    before = {"tags": list(user.tags or []), "status": user.status.value}
    if FLAGGED_TAG not in (user.tags or []):
        user.tags = checked_tags([*(user.tags or []), FLAGGED_TAG])
    if note.strip():
        session.add(AdminUserNote(user_id=user.id, author_id=actor.id, body=note.strip()))
    if disable and user.status is UserStatus.active:
        user.status = UserStatus.disabled
        await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit(
        session,
        actor,
        "user.flagged",
        target_type="user",
        target_id=user.id,
        before=before,
        after={"tags": user.tags, "status": user.status.value, "note": note.strip()},
    )
    await session.commit()


# --- C1. Feature flags -----------------------------------------------------------------------


async def list_flags(session: AsyncSession) -> list[FeatureFlagRead]:
    rows = {
        row.key: row
        for row in await session.scalars(
            select(FeatureFlag).execution_options(populate_existing=True)
        )
    }
    user_ids: set[uuid.UUID | None] = set()
    for row in rows.values():
        user_ids.update(uuid.UUID(key) for key in (row.user_overrides or {}))
    emails = await _emails(session, user_ids)
    result = []
    for key in FeatureKey:
        flag = rows.get(key)
        result.append(
            FeatureFlagRead(
                key=key,
                is_enabled=flag.is_enabled if flag else FEATURE_DEFAULTS[key],
                is_default=flag is None,
                plan_overrides=dict(flag.plan_overrides or {}) if flag else {},
                user_overrides=[
                    UserOverrideRead(
                        user_id=uuid.UUID(user_id),
                        email=emails.get(uuid.UUID(user_id)),
                        is_enabled=bool(value),
                    )
                    for user_id, value in (flag.user_overrides or {}).items()
                ]
                if flag
                else [],
            )
        )
    return result


async def update_flag(
    session: AsyncSession, key: FeatureKey, body: FeatureFlagUpdate, actor: User
) -> None:
    plan_codes = set(await session.scalars(select(Plan.code)))
    unknown = set(body.plan_overrides) - plan_codes
    if unknown:
        raise InvalidInputError("Unknown plan.", {"plans": sorted(unknown)})
    wanted = {normalize_email(item.email): item.is_enabled for item in body.user_overrides}
    found = dict(
        (await session.execute(select(User.email, User.id).where(User.email.in_(wanted)))).all()
    )
    missing = sorted(set(wanted) - set(found))
    if missing:
        raise InvalidInputError("No user with this email.", {"emails": missing})
    row = await session.scalar(select(FeatureFlag).where(FeatureFlag.key == key).with_for_update())
    before = (
        {
            "is_enabled": row.is_enabled,
            "plan_overrides": row.plan_overrides,
            "user_overrides": row.user_overrides,
        }
        if row
        else {"is_enabled": FEATURE_DEFAULTS[key], "default": True}
    )
    if row is None:
        row = FeatureFlag(key=key, is_enabled=body.is_enabled)
        session.add(row)
    row.is_enabled = body.is_enabled
    row.plan_overrides = dict(body.plan_overrides)
    row.user_overrides = {str(found[email]): value for email, value in wanted.items()}
    audit(
        session,
        actor,
        "flag.updated",
        target_type="feature_flag",
        target_id=key.value,
        before=before,
        after={
            "is_enabled": row.is_enabled,
            "plan_overrides": row.plan_overrides,
            "user_overrides": row.user_overrides,
        },
    )
    await session.commit()
    platform_controls.clear_cache()


# --- C2. Engines -----------------------------------------------------------------------------


async def _group_counts(session: AsyncSession, status: JobStatus) -> dict[str, int]:
    rows = await session.execute(
        select(PROVIDER_GROUP, func.count()).where(Job.status == status).group_by(PROVIDER_GROUP)
    )
    return {group: count for group, count in rows.all() if group is not None}


async def list_engines(session: AsyncSession) -> list[EngineSwitchRead]:
    rows = {
        row.engine: row
        for row in await session.scalars(
            select(EngineSwitch).execution_options(populate_existing=True)
        )
    }
    emails = await _emails(session, {row.changed_by for row in rows.values()})
    queued = await _group_counts(session, JobStatus.queued)
    running = await _group_counts(session, JobStatus.running)
    return [
        EngineSwitchRead(
            engine=engine,
            is_enabled=rows[engine].is_enabled if engine in rows else True,
            reason=rows[engine].reason if engine in rows else "",
            changed_by_email=_email_of(emails, rows[engine].changed_by) if engine in rows else None,
            changed_at=rows[engine].updated_at if engine in rows else None,
            queued_jobs=queued.get(engine.value, 0),
            running_jobs=running.get(engine.value, 0),
        )
        for engine in EngineName
    ]


async def update_engine(
    session: AsyncSession, engine: EngineName, body: EngineSwitchUpdate, actor: User
) -> None:
    reason = body.reason.strip()
    if not body.is_enabled and not 3 <= len(reason) <= 200:
        raise InvalidInputError("Say why the engine is off (3 to 200 characters).")
    row = await session.scalar(
        select(EngineSwitch).where(EngineSwitch.engine == engine).with_for_update()
    )
    before = {"is_enabled": row.is_enabled, "reason": row.reason} if row else {"is_enabled": True}
    if row is None:
        row = EngineSwitch(engine=engine)
        session.add(row)
    row.is_enabled = body.is_enabled
    row.reason = "" if body.is_enabled else reason
    row.changed_by = actor.id
    audit(
        session,
        actor,
        "engine.enabled" if body.is_enabled else "engine.disabled",
        target_type="engine",
        target_id=engine.value,
        before=before,
        after={"is_enabled": row.is_enabled, "reason": row.reason},
    )
    await session.commit()
    platform_controls.clear_cache()


# --- C3. Announcements -----------------------------------------------------------------------


def _is_live(row: Announcement, now: datetime) -> bool:
    return row.is_active and row.starts_at <= now and (row.ends_at is None or row.ends_at > now)


def _announcement_read(row: Announcement, now: datetime) -> AnnouncementAdminRead:
    return AnnouncementAdminRead(
        id=row.id,
        level=row.level,
        text=row.text,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        audience=row.audience,
        audience_value=row.audience_value,
        is_active=row.is_active,
        is_live=_is_live(row, now),
        created_at=row.created_at,
    )


def _announcement_snapshot(row: Announcement) -> dict[str, Any]:
    return {
        "level": row.level.value,
        "text": row.text,
        "starts_at": row.starts_at.isoformat(),
        "ends_at": row.ends_at.isoformat() if row.ends_at else None,
        "audience": row.audience.value,
        "audience_value": row.audience_value,
        "is_active": row.is_active,
    }


async def list_announcements(session: AsyncSession) -> list[AnnouncementAdminRead]:
    now = _now()
    rows = await session.scalars(
        select(Announcement)
        .order_by(Announcement.starts_at.desc())
        .execution_options(populate_existing=True)
    )
    return [_announcement_read(row, now) for row in rows]


def _check_announcement(body: AnnouncementWrite) -> None:
    if body.audience is AnnouncementAudience.all and body.audience_value:
        raise InvalidInputError("An announcement for everyone has no audience value.")
    if body.audience is not AnnouncementAudience.all and not body.audience_value.strip():
        raise InvalidInputError("Name the plan or tag the announcement is for.")
    if body.ends_at is not None and body.ends_at <= (body.starts_at or _now()):
        raise InvalidInputError("The announcement must end after it starts.")


def _apply_announcement(row: Announcement, body: AnnouncementWrite) -> None:
    row.level = body.level
    row.text = body.text.model_dump()
    row.starts_at = body.starts_at or row.starts_at or _now()
    row.ends_at = body.ends_at
    row.audience = body.audience
    row.audience_value = body.audience_value.strip().lower()
    row.is_active = body.is_active


async def create_announcement(session: AsyncSession, body: AnnouncementWrite, actor: User) -> None:
    _check_announcement(body)
    row = Announcement(starts_at=body.starts_at or _now())
    _apply_announcement(row, body)
    session.add(row)
    await session.flush()
    audit(
        session,
        actor,
        "announcement.created",
        target_type="announcement",
        target_id=row.id,
        after=_announcement_snapshot(row),
    )
    await session.commit()


async def update_announcement(
    session: AsyncSession, announcement_id: uuid.UUID, body: AnnouncementWrite, actor: User
) -> None:
    _check_announcement(body)
    row = await session.get(Announcement, announcement_id, with_for_update=True)
    if row is None:
        raise NotFoundError("Announcement not found.")
    before = _announcement_snapshot(row)
    _apply_announcement(row, body)
    audit(
        session,
        actor,
        "announcement.updated",
        target_type="announcement",
        target_id=row.id,
        before=before,
        after=_announcement_snapshot(row),
    )
    await session.commit()


async def delete_announcement(
    session: AsyncSession, announcement_id: uuid.UUID, actor: User
) -> None:
    row = await session.get(Announcement, announcement_id, with_for_update=True)
    if row is None:
        raise NotFoundError("Announcement not found.")
    audit(
        session,
        actor,
        "announcement.deleted",
        target_type="announcement",
        target_id=row.id,
        before=_announcement_snapshot(row),
    )
    await session.delete(row)
    await session.commit()


# --- C4. Maintenance and spend alerts --------------------------------------------------------


async def _setting(session: AsyncSession, key: str) -> PlatformSetting | None:
    return await session.get(PlatformSetting, key, with_for_update=True, populate_existing=True)


async def read_maintenance(session: AsyncSession) -> MaintenanceAdminRead:
    row = await session.get(PlatformSetting, MAINTENANCE_KEY, populate_existing=True)
    value = row.value if row else {}
    return MaintenanceAdminRead(
        is_on=bool(value.get("is_on")), message=dict(value.get("message") or {})
    )


async def set_maintenance(session: AsyncSession, body: MaintenanceWrite, actor: User) -> None:
    message = {
        language: text_value.strip()[:500]
        for language, text_value in body.message.items()
        if language in ("en", "az") and text_value.strip()
    }
    row = await _setting(session, MAINTENANCE_KEY)
    before = dict(row.value) if row else {"is_on": False}
    value = {"is_on": body.is_on, "message": message}
    if row is None:
        session.add(PlatformSetting(key=MAINTENANCE_KEY, value=value))
    else:
        row.value = value
    audit(
        session,
        actor,
        "maintenance.on" if body.is_on else "maintenance.off",
        target_type="platform_setting",
        target_id=MAINTENANCE_KEY,
        before=before,
        after=value,
    )
    await session.commit()
    platform_controls.clear_cache()


async def read_spend_alerts(session: AsyncSession) -> SpendAlerts:
    row = await session.get(PlatformSetting, SPEND_ALERTS_KEY, populate_existing=True)
    return SpendAlerts.model_validate(row.value if row else {})


async def set_spend_alerts(session: AsyncSession, body: SpendAlerts, actor: User) -> None:
    value = {key: (str(amount) if amount is not None else None) for key, amount in body}
    row = await _setting(session, SPEND_ALERTS_KEY)
    before = dict(row.value) if row else {}
    if row is None:
        session.add(PlatformSetting(key=SPEND_ALERTS_KEY, value=value))
    else:
        row.value = value
    audit(
        session,
        actor,
        "spend_alerts.updated",
        target_type="platform_setting",
        target_id=SPEND_ALERTS_KEY,
        before=before,
        after=value,
    )
    await session.commit()
    platform_controls.clear_cache()


# --- C5. Invites and the waitlist ------------------------------------------------------------


def new_invite_code() -> str:
    """Ten characters without look-alikes (no 0 / O, 1 / I)."""
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LENGTH))


async def list_invites(session: AsyncSession) -> list[InviteRead]:
    rows = list(
        await session.scalars(
            select(InviteCode)
            .order_by(InviteCode.created_at.desc())
            .limit(500)
            .execution_options(populate_existing=True)
        )
    )
    emails = await _emails(session, {row.created_by for row in rows})
    return [
        InviteRead(
            id=row.id,
            code=row.code,
            note=row.note,
            expires_at=row.expires_at,
            created_by_email=emails.get(row.created_by) if row.created_by else None,
            used_email=row.used_email,
            used_at=row.used_at,
            created_at=row.created_at,
        )
        for row in rows
    ]


async def create_invites(session: AsyncSession, body: InviteCreate, actor: User) -> list[str]:
    if body.expires_at is not None and body.expires_at <= _now():
        raise InvalidInputError("The invite must expire in the future.")
    codes: list[str] = []
    taken = set(await session.scalars(select(InviteCode.code)))
    while len(codes) < body.count:
        code = new_invite_code()
        if code in taken or code in codes:
            continue
        codes.append(code)
        session.add(
            InviteCode(
                code=code, expires_at=body.expires_at, note=body.note.strip(), created_by=actor.id
            )
        )
    audit(
        session,
        actor,
        "invite.created",
        target_type="invite_codes",
        target_id=len(codes),
        after={"codes": codes, "note": body.note.strip()},
    )
    await session.commit()
    return codes


async def delete_invite(session: AsyncSession, invite_id: uuid.UUID, actor: User) -> None:
    row = await session.get(InviteCode, invite_id, with_for_update=True)
    if row is None:
        raise NotFoundError("Invite not found.")
    if row.used_at is not None:
        raise InvalidTransitionError("A used invite stays in the history.", {"reason": "used"})
    audit(
        session,
        actor,
        "invite.deleted",
        target_type="invite_code",
        target_id=row.id,
        before={"code": row.code},
    )
    await session.delete(row)
    await session.commit()


async def approve_oldest(session: AsyncSession, count: int, actor: User) -> ApproveOldestResult:
    ids = list(
        await session.scalars(
            select(WaitlistRequest.id)
            .where(WaitlistRequest.status == WaitlistStatus.pending)
            .order_by(WaitlistRequest.created_at, WaitlistRequest.id)
            .limit(count)
        )
    )
    for request_id in ids:
        await admin_service.decide_waitlist(session, request_id, approve=True, actor=actor)
    return ApproveOldestResult(approved=len(ids))


# --- D1. Providers ---------------------------------------------------------------------------


def _caps(settings: Settings) -> dict[EngineName, int]:
    return {
        EngineName.gemini: settings.gemini_global_concurrency,
        EngineName.elevenlabs: settings.elevenlabs_global_concurrency,
        EngineName.runpod: settings.runpod_global_concurrency,
    }


async def providers(session: AsyncSession, settings: Settings) -> ProvidersRead:
    now = _now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)

    async def costs(since: datetime) -> dict[str, tuple[Decimal, int]]:
        rows = await session.execute(
            select(
                GenerationCost.provider,
                func.coalesce(func.sum(GenerationCost.cost_usd), 0),
                func.count(),
            )
            .where(GenerationCost.created_at >= since)
            .group_by(GenerationCost.provider)
        )
        return {provider: (Decimal(total or 0), count) for provider, total, count in rows.all()}

    today = await costs(day)
    this_month = await costs(month)
    throttles = dict(
        (
            await session.execute(
                select(ProviderThrottle.provider, func.count())
                .where(ProviderThrottle.created_at >= day)
                .group_by(ProviderThrottle.provider)
            )
        ).all()
    )
    running = await _group_counts(session, JobStatus.running)
    current = await platform_controls.controls(session)
    caps = _caps(settings)
    result = []
    for engine in EngineName:
        spend_today, requests_today = today.get(engine.value, (_ZERO, 0))
        spend_month, requests_month = this_month.get(engine.value, (_ZERO, 0))
        raw_alert = current.spend_alerts.get(engine.value)
        alert = Decimal(str(raw_alert)) if raw_alert is not None else None
        result.append(
            ProviderRead(
                provider=engine,
                spend_today_usd=spend_today,
                spend_month_usd=spend_month,
                requests_today=requests_today,
                requests_month=requests_month,
                throttled_today=int(throttles.get(engine.value, 0)),
                running_jobs=running.get(engine.value, 0),
                cap=caps[engine],
                is_enabled=engine not in current.disabled_engines,
                alert_usd=alert,
                is_over_alert=alert is not None and spend_today >= alert,
            )
        )
    return ProvidersRead(providers=result)


# --- D2. Health ------------------------------------------------------------------------------


async def health(
    session: AsyncSession, settings: Settings, object_storage: S3ObjectStorage | None
) -> OpsHealthRead:
    now = _now()
    since = now - timedelta(hours=24)
    queue_rows = (
        await session.execute(
            select(Job.job_type, Job.status, func.count())
            .where(Job.status.in_(_ACTIVE_JOBS))
            .group_by(Job.job_type, Job.status)
        )
    ).all()
    depth: dict[JobType, dict[JobStatus, int]] = defaultdict(dict)
    for job_type, status, count in queue_rows:
        depth[job_type][status] = count
    queue = [
        QueueDepth(
            job_type=job_type,
            queued=counts.get(JobStatus.queued, 0),
            running=counts.get(JobStatus.running, 0),
        )
        for job_type, counts in sorted(depth.items())
    ]
    workers = [
        WorkerRead(
            worker_id=row.worker_id,
            hostname=row.hostname,
            running_jobs=row.running_jobs,
            last_seen_at=row.updated_at,
            is_stale=(now - row.updated_at).total_seconds() > HEARTBEAT_STALE_SECONDS,
        )
        for row in await session.scalars(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.updated_at.desc())
        )
    ]
    hour = func.date_trunc("hour", Job.finished_at)
    hour_rows = (
        await session.execute(
            select(hour, Job.status, func.count())
            .where(
                Job.finished_at >= since,
                Job.status.in_((JobStatus.succeeded, JobStatus.failed)),
            )
            .group_by(hour, Job.status)
        )
    ).all()
    by_hour: dict[datetime, dict[JobStatus, int]] = defaultdict(dict)
    for moment, status, count in hour_rows:
        by_hour[moment][status] = count
    start = since.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    hours = []
    for index in range(24):
        moment = start + timedelta(hours=index)
        counts = by_hour.get(moment, {})
        hours.append(
            HourBucket(
                hour=moment,
                succeeded=counts.get(JobStatus.succeeded, 0),
                failed=counts.get(JobStatus.failed, 0),
            )
        )
    finished = sum(bucket.succeeded + bucket.failed for bucket in hours)
    failed = sum(bucket.failed for bucket in hours)
    seconds = func.extract("epoch", Job.finished_at - Job.started_at)
    slow_rows = (
        await session.execute(
            select(Job.id, Job.job_type, Job.status, seconds, Job.owner_id)
            .where(Job.finished_at >= since, Job.started_at.is_not(None))
            .order_by(seconds.desc())
            .limit(10)
        )
    ).all()
    owners = await _emails(session, {row[4] for row in slow_rows})
    slowest = [
        SlowJob(
            id=job_id,
            job_type=job_type,
            status=status,
            seconds=float(duration or 0),
            owner_email=owners.get(owner_id),
        )
        for job_id, job_type, status, duration, owner_id in slow_rows
    ]
    grouped: dict[tuple[str, int], list[Any]] = defaultdict(list)
    for error in recent_errors(now=now):
        grouped[(error.code, error.status)].append(error)
    errors = sorted(
        (
            ErrorCount(
                code=code,
                status=status,
                count=len(items),
                request_ids=[item.request_id for item in items[-5:]][::-1],
                last_at=max(item.at for item in items),
            )
            for (code, status), items in grouped.items()
        ),
        key=lambda item: item.count,
        reverse=True,
    )
    failure_rows = (
        await session.execute(
            select(Job.job_type, func.count())
            .where(Job.status == JobStatus.failed, Job.finished_at >= since)
            .group_by(Job.job_type)
            .order_by(func.count().desc())
        )
    ).all()
    storage_total = int(
        await session.scalar(select(func.coalesce(func.sum(UserStorageUsage.bytes), 0))) or 0
    )
    top_rows = (
        await session.execute(
            select(UserStorageUsage.user_id, User.email, UserStorageUsage.bytes)
            .join(User, User.id == UserStorageUsage.user_id)
            .order_by(UserStorageUsage.bytes.desc())
            .limit(20)
        )
    ).all()
    runpod_objects: int | None = None
    if object_storage is not None:
        try:
            runpod_objects = await object_storage.count_objects("runpod/")
        except Exception:
            runpod_objects = None
    database_bytes = int(
        await session.scalar(text("SELECT pg_database_size(current_database())")) or 0
    )
    return OpsHealthRead(
        queue=queue,
        jobs_queued=sum(item.queued for item in queue),
        jobs_running=sum(item.running for item in queue),
        workers=workers,
        hours=hours,
        failure_rate=failed / finished if finished else 0.0,
        slowest=slowest,
        errors=errors,
        failures_by_type=[
            FailureCount(job_type=job_type, count=count) for job_type, count in failure_rows
        ],
        storage_total_bytes=storage_total,
        storage_top=[
            StorageUser(user_id=user_id, email=email, bytes=size)
            for user_id, email, size in top_rows
        ],
        runpod_objects=runpod_objects,
        engines=await admin_service.engine_statuses(session, settings),
        database_bytes=database_bytes,
        disk=await admin_service.disk_summary(session, settings),
        checked_at=now,
    )


# --- D3. Analytics ---------------------------------------------------------------------------


def _days(now: datetime, count: int) -> list[str]:
    today = now.date()
    return [(today - timedelta(days=count - 1 - index)).isoformat() for index in range(count)]


async def analytics(session: AsyncSession) -> AnalyticsRead:
    now = _now()
    since = now - timedelta(days=30)
    day_of_user = cast(User.created_at, Date)
    signup_rows = dict(
        (
            await session.execute(
                select(day_of_user, func.count())
                .where(User.created_at >= since, User.email.is_not(None))
                .group_by(day_of_user)
            )
        ).all()
    )
    days = _days(now, 30)
    signups = [
        DayCount(day=day, count=int(signup_rows.get(datetime.fromisoformat(day).date(), 0)))
        for day in days
    ]
    signed_up = int(
        await session.scalar(select(func.count()).select_from(User).where(User.email.is_not(None)))
        or 0
    )
    with_series = set(
        await session.scalars(
            select(Series.owner_id).where(Series.is_library.is_(False)).distinct()
        )
    )
    with_projects = set(await session.scalars(select(Project.owner_id).distinct()))
    first_work = len(with_projects | with_series)

    async def owners_with(*conditions: Any) -> int:
        return int(
            await session.scalar(select(func.count(func.distinct(Job.owner_id))).where(*conditions))
            or 0
        )

    first_script = await owners_with(
        Job.job_type == JobType.generate_script, Job.status == JobStatus.succeeded
    )
    first_image = int(
        await session.scalar(
            select(func.count(func.distinct(Project.owner_id)))
            .select_from(ImageAsset)
            .join(Scene, Scene.id == ImageAsset.scene_id)
            .join(Project, Project.id == Scene.project_id)
            .where(ImageAsset.status == ContentStatus.approved)
        )
        or 0
    )
    first_render = await owners_with(
        Job.job_type == JobType.render_video, Job.status == JobStatus.succeeded
    )
    week = func.date_trunc("week", Job.created_at)
    week_rows: dict[datetime, int] = dict(
        (
            await session.execute(
                select(week, func.count(func.distinct(Job.owner_id)))
                .where(Job.created_at >= now - timedelta(weeks=8))
                .group_by(week)
            )
        ).all()
    )
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    weekly = []
    for index in range(8):
        start = monday - timedelta(weeks=7 - index)
        count = next((value for key, value in week_rows.items() if key.date() == start.date()), 0)
        weekly.append(WeekCount(week=start.date().isoformat(), count=int(count)))
    render_day = cast(Job.finished_at, Date)
    render_rows = dict(
        (
            await session.execute(
                select(render_day, func.count())
                .where(
                    Job.job_type == JobType.render_video,
                    Job.status == JobStatus.succeeded,
                    Job.finished_at >= since,
                )
                .group_by(render_day)
            )
        ).all()
    )
    renders = [
        DayCount(day=day, count=int(render_rows.get(datetime.fromisoformat(day).date(), 0)))
        for day in days
    ]
    rendered_projects = select(Job.project_id).where(
        Job.job_type == JobType.render_video,
        Job.status == JobStatus.succeeded,
        Job.project_id.is_not(None),
    )
    finished_count = int(
        await session.scalar(
            select(func.count(func.distinct(Job.project_id))).where(
                Job.job_type == JobType.render_video,
                Job.status == JobStatus.succeeded,
                Job.project_id.is_not(None),
            )
        )
        or 0
    )
    finished_cost = Decimal(
        await session.scalar(
            select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
                GenerationCost.project_id.in_(rendered_projects)
            )
        )
        or 0
    )
    language = func.coalesce(
        Project.language,
        select(Series.language).where(Series.id == Project.series_id).scalar_subquery(),
    )
    language_rows = (
        await session.execute(
            select(language, func.count()).group_by(language).order_by(func.count().desc()).limit(8)
        )
    ).all()
    format_rows = (
        await session.execute(select(Project.format, func.count()).group_by(Project.format))
    ).all()
    return AnalyticsRead(
        signups=signups,
        funnel=[
            FunnelStep(step="signed_up", users=signed_up),
            FunnelStep(step="first_work", users=first_work),
            FunnelStep(step="first_script", users=first_script),
            FunnelStep(step="first_image", users=first_image),
            FunnelStep(step="first_render", users=first_render),
        ],
        weekly_active=weekly,
        renders=renders,
        cost_per_video_usd=(finished_cost / finished_count).quantize(Decimal("0.0001"))
        if finished_count
        else None,
        languages=[
            LabelCount(label=label or "unknown", count=count) for label, count in language_rows
        ],
        formats=[LabelCount(label=item.value, count=count) for item, count in format_rows],
    )


# --- D4. Content review ----------------------------------------------------------------------


async def content(session: AsyncSession) -> ContentRead:
    image_rows = (
        await session.execute(
            select(
                ImageAsset.id, Project.id, Project.title, Project.owner_id, ImageAsset.created_at
            )
            .join(Scene, Scene.id == ImageAsset.scene_id)
            .join(Project, Project.id == Scene.project_id)
            .where(
                ImageAsset.is_current,
                ImageAsset.kind == ImageKind.scene,
                ImageAsset.file_path.is_not(None),
            )
            .order_by(ImageAsset.created_at.desc())
            .limit(48)
        )
    ).all()
    render_rows = (
        await session.execute(
            select(
                RenderAsset.id, Project.id, Project.title, Project.owner_id, RenderAsset.created_at
            )
            .join(Project, Project.id == RenderAsset.project_id)
            .where(
                RenderAsset.is_current,
                RenderAsset.file_path.is_not(None),
                RenderAsset.status.in_((ContentStatus.pending_approval, ContentStatus.approved)),
            )
            .order_by(RenderAsset.created_at.desc())
            .limit(24)
        )
    ).all()
    owner_ids = {row[3] for row in (*image_rows, *render_rows)}
    owners = (
        {
            user.id: user
            for user in await session.scalars(select(User).where(User.id.in_(owner_ids)))
        }
        if owner_ids
        else {}
    )

    def item(kind: Any, row: Any) -> ContentItem:
        asset_id, project_id, title, owner_id, created_at = row
        owner = owners.get(owner_id)
        return ContentItem(
            kind=kind,
            asset_id=asset_id,
            project_id=project_id,
            project_title=title,
            owner_id=owner_id,
            owner_email=owner.email if owner else None,
            owner_tags=list(owner.tags or []) if owner else [],
            created_at=created_at,
        )

    return ContentRead(
        images=[item("image", row) for row in image_rows],
        renders=[item("render", row) for row in render_rows],
    )


# --- E. Search -------------------------------------------------------------------------------


async def search(session: AsyncSession, query: str) -> SearchRead:
    term = query.strip()
    if len(term) < 2:
        return SearchRead(hits=[])
    pattern = f"%{term.lower()}%"
    hits: list[SearchHit] = []
    for user in await session.scalars(
        select(User)
        .where(
            or_(func.lower(User.email).like(pattern), func.lower(User.display_name).like(pattern))
        )
        .order_by(User.created_at.desc())
        .limit(8)
    ):
        hits.append(
            SearchHit(
                kind="user",
                id=user.id,
                title=user.email or user.display_name,
                subtitle=user.display_name,
                user_id=user.id,
            )
        )
    for project in await session.scalars(
        select(Project)
        .where(func.lower(Project.title).like(pattern))
        .order_by(Project.updated_at.desc())
        .limit(8)
    ):
        hits.append(
            SearchHit(
                kind="project",
                id=project.id,
                title=project.title,
                subtitle=project.stage.value,
                user_id=project.owner_id,
            )
        )
    for item in await session.scalars(
        select(Series)
        .where(func.lower(Series.title).like(pattern), Series.is_library.is_(False))
        .order_by(Series.updated_at.desc())
        .limit(8)
    ):
        hits.append(
            SearchHit(
                kind="series", id=item.id, title=item.title, subtitle="", user_id=item.owner_id
            )
        )
    transaction_filter: list[ColumnElement[bool]] = [
        func.lower(BillingTransaction.external_id).like(pattern)
    ]
    with contextlib.suppress(ValueError):
        transaction_filter.append(BillingTransaction.id == uuid.UUID(term))
    for transaction in await session.scalars(
        select(BillingTransaction)
        .where(or_(*transaction_filter))
        .order_by(BillingTransaction.billed_at.desc())
        .limit(8)
    ):
        hits.append(
            SearchHit(
                kind="transaction",
                id=transaction.id,
                title=transaction.external_id,
                subtitle=f"{transaction.kind.value} · ${transaction.amount_usd}",
                user_id=transaction.user_id,
            )
        )
    return SearchRead(hits=hits)
