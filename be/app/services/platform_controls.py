"""M43: what admins switch on and off for the platform: feature flags, engine kill
switches, and maintenance mode (`plans/milestones/M43/M43-decisions.md` C1, C2, C4).

Every value is read through this module and cached per process for `CACHE_SECONDS`, so a
request costs no extra queries most of the time; an admin's change clears this process's
cache at once (other API processes see it within the cache time).
"""

import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import AnnouncementAudience, EngineName, FeatureKey
from app.db.models.billing import Plan
from app.db.models.platform import Announcement, EngineSwitch, FeatureFlag, PlatformSetting
from app.db.models.user import User
from app.errors import MaintenanceError
from app.services.entitlements import FREE_PLAN_CODE

CACHE_SECONDS = 30.0
MAINTENANCE_KEY = "maintenance"
SPEND_ALERTS_KEY = "spend_alerts"
MAINTENANCE_RETRY_AFTER_SECONDS = 60

# Every feature is on until an admin turns it off, except open sign-ups.
FEATURE_DEFAULTS: Mapping[FeatureKey, bool] = {
    key: key is not FeatureKey.open_signups for key in FeatureKey
}


@dataclass(frozen=True)
class FlagState:
    is_enabled: bool
    plan_overrides: Mapping[str, bool] = field(default_factory=dict)
    user_overrides: Mapping[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class Maintenance:
    is_on: bool = False
    message: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Controls:
    flags: Mapping[FeatureKey, FlagState]
    # The engines that are off, with the admin's reason.
    disabled_engines: Mapping[EngineName, str]
    maintenance: Maintenance
    spend_alerts: Mapping[str, float | None]


_cache: tuple[float, Controls] | None = None


def clear_cache() -> None:
    global _cache
    _cache = None


async def _load(session: AsyncSession) -> Controls:
    flags: dict[FeatureKey, FlagState] = {
        key: FlagState(is_enabled=default) for key, default in FEATURE_DEFAULTS.items()
    }
    for row in await session.scalars(select(FeatureFlag)):
        flags[row.key] = FlagState(
            is_enabled=row.is_enabled,
            plan_overrides=dict(row.plan_overrides or {}),
            user_overrides=dict(row.user_overrides or {}),
        )
    disabled = {
        row.engine: row.reason
        for row in await session.scalars(
            select(EngineSwitch).where(EngineSwitch.is_enabled.is_(False))
        )
    }
    settings = {
        row.key: row.value
        for row in await session.scalars(
            select(PlatformSetting).where(
                PlatformSetting.key.in_((MAINTENANCE_KEY, SPEND_ALERTS_KEY))
            )
        )
    }
    maintenance_value: Mapping[str, Any] = settings.get(MAINTENANCE_KEY) or {}
    return Controls(
        flags=flags,
        disabled_engines=disabled,
        maintenance=Maintenance(
            is_on=bool(maintenance_value.get("is_on")),
            message=dict(maintenance_value.get("message") or {}),
        ),
        spend_alerts=dict(settings.get(SPEND_ALERTS_KEY) or {}),
    )


async def controls(session: AsyncSession) -> Controls:
    """The current controls (cached for `CACHE_SECONDS`)."""
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    loaded = await _load(session)
    _cache = (now, loaded)
    return loaded


async def plan_code_of(session: AsyncSession, user: User) -> str:
    if user.plan_id is None:
        return FREE_PLAN_CODE
    code = await session.scalar(select(Plan.code).where(Plan.id == user.plan_id))
    return code or FREE_PLAN_CODE


def flag_value(state: FlagState, *, user_id: uuid.UUID | None, plan_code: str | None) -> bool:
    """Pure: a user override wins over a plan override, which wins over the global value."""
    if user_id is not None and str(user_id) in state.user_overrides:
        return bool(state.user_overrides[str(user_id)])
    if plan_code is not None and plan_code in state.plan_overrides:
        return bool(state.plan_overrides[plan_code])
    return state.is_enabled


async def disabled_features(session: AsyncSession, user: User | None) -> frozenset[FeatureKey]:
    """The features that are off for `user` (for nobody in particular: the global value
    and no overrides)."""
    current = await controls(session)
    plan_code = await plan_code_of(session, user) if user is not None else None
    user_id = user.id if user is not None else None
    return frozenset(
        key
        for key, state in current.flags.items()
        if not flag_value(state, user_id=user_id, plan_code=plan_code)
    )


async def is_enabled(session: AsyncSession, key: FeatureKey, user: User | None) -> bool:
    return key not in await disabled_features(session, user)


def maintenance_error(maintenance: Maintenance) -> MaintenanceError:
    message = maintenance.message.get("en") or (
        "Zoetale is under maintenance. You can look at your work, but not change it right now."
    )
    return MaintenanceError(
        message,
        {"reason": "maintenance"},
        retry_after_seconds=MAINTENANCE_RETRY_AFTER_SECONDS,
    )


async def live_announcements(
    session: AsyncSession, user: User, *, now: datetime | None = None
) -> list[Announcement]:
    """The active announcements shown to `user` now (by plan or tag when they target one),
    newest first."""
    moment = now or datetime.now(UTC)
    rows = await session.scalars(
        select(Announcement)
        .where(
            Announcement.is_active,
            Announcement.starts_at <= moment,
            or_(Announcement.ends_at.is_(None), Announcement.ends_at > moment),
        )
        .order_by(Announcement.starts_at.desc())
    )
    plan_code = await plan_code_of(session, user)
    tags = set(user.tags or [])
    return [
        row
        for row in rows
        if row.audience is AnnouncementAudience.all
        or (row.audience is AnnouncementAudience.plan and row.audience_value == plan_code)
        or (row.audience is AnnouncementAudience.tag and row.audience_value in tags)
    ]
