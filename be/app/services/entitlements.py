"""What a user may use and store: the one place limits come from (M38, M23; M42 plans).

Each key resolves in order: the user's own override (an admin's per-user limit: the three M38
columns, and M43's `users.entitlement_overrides` for the other keys), then the
plan the user's subscription gives (`users.plan_id`), then the Free plan, then the server's
defaults. An admin without a subscription gets the public plan with the highest `sort`
(every limit of the top plan) and no end card. CLAUDE.md §5 "Plans and credits".
"""

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import ColumnElement, Integer, and_, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import QueryableAttribute

from app.config import Settings
from app.db.enums import EntitlementKey, UserRole
from app.db.models.billing import Plan, PlanEntitlement
from app.db.models.user import User

FREE_PLAN_CODE = "free"
type RenderResolution = Literal["720p", "1080p"]


@dataclass(frozen=True)
class Entitlements:
    job_concurrency: int
    video_concurrency: int
    storage_quota_bytes: int
    monthly_credits: int = 0
    one_time_credits: int = 0
    max_render_resolution: RenderResolution = "1080p"
    end_card: bool = False
    priority: int = 0
    # The plan the values came from (`free` without a subscription; null without a catalog).
    plan_code: str | None = None


@dataclass(frozen=True)
class DefaultLimits:
    """The server's defaults, for code that runs without the settings object (the job
    claim, the video slots)."""

    job_concurrency: int = 2
    video_concurrency: int = 2
    storage_quota_bytes: int = 10 * 1024**3

    @classmethod
    def from_settings(cls, settings: Settings) -> "DefaultLimits":
        return cls(
            job_concurrency=settings.user_job_concurrency,
            video_concurrency=settings.user_video_concurrency,
            storage_quota_bytes=settings.user_storage_quota_bytes,
        )


class EntitlementValueError(ValueError):
    """A plan's entitlement has a value of the wrong type (an admin's catalog edit)."""


def _int(key: EntitlementKey, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise EntitlementValueError(f"Entitlement {key.value} must be a whole number ≥ 0.")
    return value


def parse_entitlement(key: EntitlementKey, value: Any) -> Any:
    """The checked value of one key; raises `EntitlementValueError` for a wrong one."""
    match key:
        case EntitlementKey.max_render_resolution:
            if value not in ("720p", "1080p"):
                raise EntitlementValueError("max_render_resolution must be 720p or 1080p.")
            return value
        case EntitlementKey.end_card:
            if not isinstance(value, bool):
                raise EntitlementValueError("end_card must be true or false.")
            return value
        case _:
            return _int(key, value)


def _value(key: EntitlementKey, *plans: Plan | None) -> Any:
    for plan in plans:
        if plan is None:
            continue
        value = plan.entitlement(key)
        if value is not None:
            return parse_entitlement(key, value)
    return None


def resolve(
    user: User,
    defaults: DefaultLimits,
    *,
    plan: Plan | None,
    free: Plan | None,
    is_admin_plan: bool = False,
) -> Entitlements:
    """Pure: the user's entitlements from their plan (or None) and the Free plan."""

    overrides = user.entitlement_overrides or {}

    def pick(key: EntitlementKey, override: int | None, default: Any) -> Any:
        if override is not None:
            return override
        if overrides.get(key.value) is not None:
            return parse_entitlement(key, overrides[key.value])
        value = _value(key, plan, free)
        return default if value is None else value

    end_card = bool(pick(EntitlementKey.end_card, None, False))
    has_end_card_override = overrides.get(EntitlementKey.end_card.value) is not None
    source = plan if plan is not None else free
    return Entitlements(
        job_concurrency=pick(
            EntitlementKey.job_concurrency, user.job_concurrency, defaults.job_concurrency
        ),
        video_concurrency=pick(
            EntitlementKey.video_concurrency, user.video_concurrency, defaults.video_concurrency
        ),
        storage_quota_bytes=pick(
            EntitlementKey.storage_quota_bytes,
            user.storage_quota_bytes,
            defaults.storage_quota_bytes,
        ),
        monthly_credits=pick(EntitlementKey.monthly_credits, None, 0),
        one_time_credits=pick(EntitlementKey.one_time_credits, None, 0),
        max_render_resolution=pick(EntitlementKey.max_render_resolution, None, "1080p"),
        end_card=False if is_admin_plan and not has_end_card_override else end_card,
        priority=pick(EntitlementKey.priority, None, 0),
        plan_code=source.code if source is not None else None,
    )


async def owner_has_end_card(session: AsyncSession, owner_id: Any) -> bool:
    """M45: whether the owner's plan puts the Zoetale end card on their videos (decided when
    a render, compilation render, or short is queued)."""
    owner = await session.get(User, owner_id)
    if owner is None:
        return False
    return (await entitlements(session, owner, DefaultLimits())).end_card


async def free_plan(session: AsyncSession) -> Plan | None:
    return await session.scalar(select(Plan).where(Plan.code == FREE_PLAN_CODE))


async def top_plan(session: AsyncSession) -> Plan | None:
    return await session.scalar(
        select(Plan)
        .where(Plan.is_public, Plan.archived_at.is_(None))
        .order_by(Plan.sort.desc())
        .limit(1)
    )


async def entitlements(session: AsyncSession, user: User, defaults: DefaultLimits) -> Entitlements:
    plan = await session.get(Plan, user.plan_id) if user.plan_id is not None else None
    is_admin_plan = False
    if plan is None and user.role is UserRole.admin:
        plan = await top_plan(session)
        is_admin_plan = plan is not None
    return resolve(
        user, defaults, plan=plan, free=await free_plan(session), is_admin_plan=is_admin_plan
    )


def entitlement_sql(
    key: EntitlementKey,
    *,
    override: ColumnElement[Any] | QueryableAttribute[Any] | None,
    default: int,
) -> ColumnElement[int]:
    """The same resolution as SQL over `User` (the job claim, the video slots): the user's
    override, their plan's value (an admin without a plan: the top plan's), the Free plan's,
    then `default`. Only for whole-number keys."""
    free_id = select(Plan.id).where(Plan.code == FREE_PLAN_CODE).scalar_subquery()
    top_id = (
        select(Plan.id)
        .where(Plan.is_public, Plan.archived_at.is_(None))
        .order_by(Plan.sort.desc())
        .limit(1)
        .scalar_subquery()
    )
    plan_id = case(
        (and_(User.plan_id.is_(None), User.role == UserRole.admin), top_id),
        else_=User.plan_id,
    )

    def value_of(plan: ColumnElement[Any]) -> ColumnElement[int]:
        return (
            select(cast(PlanEntitlement.value, Integer))
            .where(PlanEntitlement.plan_id == plan, PlanEntitlement.key == key)
            .correlate(User)
            .scalar_subquery()
        )

    parts: list[ColumnElement[Any] | QueryableAttribute[Any]] = (
        [] if override is None else [override]
    )
    # M43: an admin's override of the key in `users.entitlement_overrides`.
    parts.append(cast(User.entitlement_overrides[key.value].astext, Integer))
    return func.coalesce(*parts, value_of(plan_id), value_of(free_id), default)
