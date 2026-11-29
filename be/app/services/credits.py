"""M42: customers pay the platform with credits (CLAUDE.md §5 "Plans and credits").

- **Price.** `credits = ceil(usd / CREDIT_COST_USD)`; a Voice Design voice (no published
  price) adds `VOICE_DESIGN_CREDITS`.
- **Balance.** `users.credits_monthly` and `users.credits_lasting` are caches of the
  ledger (`credit_entries`): both change only in `_apply`, which writes the entry in the
  same transaction under the user's credit lock.
- **Held.** A queued or running job holds the credits of its estimate
  (`jobs.estimated_cost_usd`, stored when it is queued, the same reservation the series
  budget uses). Available = balance - held. Queueing paid work checks it under the lock
  (`check_credits`), so two requests at once never spend the same credits.
- **Settled.** When a job ends for good its actual cost is charged once
  (`settle_job`, `jobs.credits_settled_at`), capped at its held credits + 20 % and never
  past a zero balance; the monthly bucket is spent first.
- **Admins** are never checked or charged (their costs stay in the cost ledger).
"""

import logging
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Integer, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CostKind, CreditBucket, CreditEntryKind, JobStatus, JobType, UserRole
from app.db.models.billing import CreditEntry
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.user import User
from app.errors import InsufficientCreditsError

logger = logging.getLogger(__name__)

DEFAULT_CREDIT_COST_USD = Decimal("0.004")
DEFAULT_VOICE_DESIGN_CREDITS = 25
# A job is charged at most its held credits plus this share (estimates can be low).
CHARGE_CAP_FACTOR = Decimal("1.2")
_ACTIVE = (JobStatus.queued, JobStatus.running)
_CREDIT_LOCK_NAMESPACE = 17_172_042


@dataclass(frozen=True)
class CreditPricing:
    credit_cost_usd: Decimal = DEFAULT_CREDIT_COST_USD
    voice_design_credits: int = DEFAULT_VOICE_DESIGN_CREDITS

    def credits_for(self, usd: Decimal | float | int | None) -> int:
        """Whole credits for a dollar amount, rounded up (0 for nothing)."""
        if usd is None or usd <= 0:
            return 0
        return math.ceil(Decimal(str(usd)) / self.credit_cost_usd)

    def job_credits(self, job_type: JobType, estimate_usd: Decimal | None) -> int:
        flat = self.voice_design_credits if job_type is JobType.design_voice else 0
        return self.credits_for(estimate_usd) + flat


_pricing = CreditPricing()


def configure(credit_cost_usd: Decimal, voice_design_credits: int) -> None:
    """Set the process's credit pricing from the settings (the app factory, the CLI)."""
    global _pricing
    _pricing = CreditPricing(credit_cost_usd, voice_design_credits)


def current_pricing() -> CreditPricing:
    return _pricing


@dataclass(frozen=True)
class CreditBalance:
    monthly: int
    lasting: int
    held: int

    @property
    def total(self) -> int:
        return self.monthly + self.lasting

    @property
    def available(self) -> int:
        return max(0, self.total - self.held)


async def lock_credits(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialise every credit check and change of one user until the transaction ends (an
    advisory lock: it never blocks other updates of the user's row)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:user_id))"),
        {"namespace": _CREDIT_LOCK_NAMESPACE, "user_id": str(user_id)},
    )


async def held_credits(
    session: AsyncSession,
    user_id: uuid.UUID,
    pricing: CreditPricing,
    *,
    exclude_job_ids: Sequence[uuid.UUID] = (),
) -> int:
    """The credits the user's queued and running jobs hold (but `exclude_job_ids`: the
    jobs being checked)."""
    active = [Job.owner_id == user_id, Job.status.in_(_ACTIVE)]
    if exclude_job_ids:
        active.append(Job.id.not_in(exclude_job_ids))
    per_job = func.ceil(func.coalesce(Job.estimated_cost_usd, 0) / pricing.credit_cost_usd)
    held = await session.scalar(
        select(func.coalesce(func.sum(cast(per_job, Integer)), 0)).where(*active)
    )
    designs = await session.scalar(
        select(func.count()).where(*active, Job.job_type == JobType.design_voice)
    )
    return int(held or 0) + int(designs or 0) * pricing.voice_design_credits


async def _user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id, populate_existing=True)


async def balance(
    session: AsyncSession, user_id: uuid.UUID, pricing: CreditPricing
) -> CreditBalance:
    user = await _user(session, user_id)
    if user is None:
        return CreditBalance(0, 0, 0)
    return CreditBalance(
        monthly=user.credits_monthly,
        lasting=user.credits_lasting,
        held=await held_credits(session, user_id, pricing),
    )


def is_unlimited(user: User) -> bool:
    """Admins: never checked or charged."""
    return user.role is UserRole.admin


async def check_credits(
    session: AsyncSession,
    owner_id: uuid.UUID,
    needed: int,
    pricing: CreditPricing,
    *,
    exclude_job_ids: Sequence[uuid.UUID] = (),
) -> None:
    """409 `insufficient_credits` unless the owner's available credits cover `needed`.
    Takes the owner's credit lock (held until commit): the caller stores the jobs (and
    their estimates) in the same transaction, so the next check sees them as held."""
    if needed <= 0:
        return
    role = await session.scalar(select(User.role).where(User.id == owner_id))
    if role is None or role is UserRole.admin:
        return
    await lock_credits(session, owner_id)
    # Read under the lock, so a settlement that just committed is seen.
    user = await _user(session, owner_id)
    if user is None:
        return
    current = CreditBalance(
        monthly=user.credits_monthly,
        lasting=user.credits_lasting,
        held=await held_credits(session, owner_id, pricing, exclude_job_ids=exclude_job_ids),
    )
    if needed > current.available:
        raise InsufficientCreditsError(
            f"This needs {needed} credits, but only {current.available} are available.",
            {"needed": needed, "available": current.available},
        )


async def _apply(
    session: AsyncSession,
    user: User,
    kind: CreditEntryKind,
    bucket: CreditBucket,
    delta: int,
    **references: object,
) -> CreditEntry | None:
    """Write one ledger entry and move the cached balance with it. The caller holds the
    user's credit lock."""
    if delta == 0:
        return None
    if bucket is CreditBucket.monthly:
        user.credits_monthly += delta
    else:
        user.credits_lasting += delta
    return _entry(session, user, kind, bucket, delta, references)


def _entry(
    session: AsyncSession,
    user: User,
    kind: CreditEntryKind,
    bucket: CreditBucket,
    delta: int,
    references: Mapping[str, object],
) -> CreditEntry:
    entry = CreditEntry(user_id=user.id, kind=kind, bucket=bucket, delta=delta, **references)
    session.add(entry)
    return entry


async def grant(
    session: AsyncSession,
    user_id: uuid.UUID,
    credits: int,
    *,
    kind: CreditEntryKind,
    bucket: CreditBucket = CreditBucket.lasting,
    is_popup: bool | None = None,
    gift_name: dict[str, str] | None = None,
    is_zero_kept: bool = False,
    **references: object,
) -> CreditEntry | None:
    """Add credits (a grant, a purchase, a refund). Does not commit. A gift or an admin's
    grant also tells the user (M50 email, M51 notification); `is_popup` (default: only for
    an admin's grant) opens that notification as a pop-up, `gift_name` names the gift.
    M52: `is_zero_kept` writes a grant of 0 too (a month a refund covered)."""
    await lock_credits(session, user_id)
    user = await _user(session, user_id)
    if user is None or credits < 0 or (credits == 0 and not is_zero_kept):
        return None
    entry = (
        # M52: a grant of 0 changes no balance; it only records the month.
        _entry(session, user, kind, bucket, 0, references)
        if credits == 0
        else await _apply(session, user, kind, bucket, credits, **references)
    )
    if entry is not None and kind in (CreditEntryKind.admin_grant, CreditEntryKind.gift):
        # M50: "You have N credits" (imported here: the email service reads balances).
        from app.services import email_service

        await email_service.queue_credits_gifted(
            session,
            user,
            entry,
            is_popup=kind is CreditEntryKind.admin_grant if is_popup is None else is_popup,
            gift_name=gift_name,
        )
    return entry


async def deduct(
    session: AsyncSession,
    user_id: uuid.UUID,
    credits: int,
    *,
    kind: CreditEntryKind,
    **references: object,
) -> int:
    """Take up to `credits` (monthly first, then lasting, never below zero); returns what
    was taken. Does not commit."""
    await lock_credits(session, user_id)
    user = await _user(session, user_id)
    if user is None or credits <= 0:
        return 0
    return await _take(session, user, credits, kind=kind, **references)


# M52: lasting credits that were given, not bought; a refund never takes them back.
GIVEN_LASTING_KINDS = (
    CreditEntryKind.gift,
    CreditEntryKind.grant_once,
    CreditEntryKind.admin_grant,
)


async def given_lasting(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Every lasting credit the user was given (gifts, the Free plan's one-time credits,
    admin grants), spent or not."""
    total = await session.scalar(
        select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
            CreditEntry.user_id == user_id,
            CreditEntry.bucket == CreditBucket.lasting,
            CreditEntry.kind.in_(GIVEN_LASTING_KINDS),
            CreditEntry.delta > 0,
        )
    )
    return int(total or 0)


async def deduct_lasting(
    session: AsyncSession,
    user_id: uuid.UUID,
    credits: int,
    *,
    kind: CreditEntryKind,
    keep_given: bool = False,
    **references: object,
) -> int:
    """Take up to `credits` from the lasting bucket only, never below zero (a refunded
    pack). M52: `keep_given` also never goes below the credits the user was given, which
    count as spent last, so a refund takes back only bought credits. Does not commit."""
    await lock_credits(session, user_id)
    user = await _user(session, user_id)
    if user is None or credits <= 0:
        return 0
    floor = await given_lasting(session, user_id) if keep_given else 0
    taken = min(credits, max(0, user.credits_lasting - floor))
    await _apply(session, user, kind, CreditBucket.lasting, -taken, **references)
    return taken


async def deduct_monthly(
    session: AsyncSession,
    user_id: uuid.UUID,
    credits: int,
    *,
    kind: CreditEntryKind,
    **references: object,
) -> int:
    """M52: take up to `credits` from the monthly bucket only (a refunded subscription
    period), and only from what is free: never the credits queued and running jobs hold
    (they settle from the monthly bucket first, so their reservations stay covered), never
    below zero. Packs, gifts, and grants (the lasting bucket) are never touched. Returns what
    was taken. Does not commit."""
    await lock_credits(session, user_id)
    user = await _user(session, user_id)
    if user is None or credits <= 0:
        return 0
    held = await held_credits(session, user_id, current_pricing())
    taken = min(credits, max(0, user.credits_monthly - held))
    await _apply(session, user, kind, CreditBucket.monthly, -taken, **references)
    return taken


async def _take(
    session: AsyncSession, user: User, credits: int, *, kind: CreditEntryKind, **references: object
) -> int:
    from_monthly = min(credits, max(0, user.credits_monthly))
    from_lasting = min(credits - from_monthly, max(0, user.credits_lasting))
    await _apply(session, user, kind, CreditBucket.monthly, -from_monthly, **references)
    await _apply(session, user, kind, CreditBucket.lasting, -from_lasting, **references)
    return from_monthly + from_lasting


async def expire_monthly(session: AsyncSession, user_id: uuid.UUID, **references: object) -> int:
    """The monthly credits left at a period's end expire. Does not commit."""
    await lock_credits(session, user_id)
    user = await _user(session, user_id)
    if user is None or user.credits_monthly <= 0:
        return 0
    left = user.credits_monthly
    await _apply(session, user, CreditEntryKind.expire, CreditBucket.monthly, -left, **references)
    return left


@dataclass(frozen=True)
class Settlement:
    held: int
    cost: int
    charged: int


async def settle_job(
    session: AsyncSession, job_id: uuid.UUID, pricing: CreditPricing
) -> Settlement | None:
    """Charge a finished job's actual cost once (None when it was already settled or is
    not finished). Does not commit."""
    job = await session.get(Job, job_id)
    if job is None:
        return None
    await lock_credits(session, job.owner_id)
    job = await session.get(Job, job_id, populate_existing=True, with_for_update=True)
    if job is None or job.credits_settled_at is not None or job.status in _ACTIVE:
        return None
    held = pricing.job_credits(job.job_type, job.estimated_cost_usd)
    actual_usd = await session.scalar(
        select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
            GenerationCost.job_id == job.id
        )
    )
    designed = await session.scalar(
        select(func.count()).where(
            GenerationCost.job_id == job.id, GenerationCost.kind == CostKind.voice_design
        )
    )
    cost = pricing.credits_for(Decimal(actual_usd or 0)) + (
        pricing.voice_design_credits if designed else 0
    )
    cap = math.ceil(held * CHARGE_CAP_FACTOR) if held > 0 else cost
    due = min(cost, cap)
    if cost > cap:
        logger.info("Job %s cost %d credits; %d charged (the cap)", job.id, cost, cap)
    job.reserved_credits = held
    job.credits_settled_at = datetime.now(UTC)
    user = await _user(session, job.owner_id)
    charged = 0
    if user is not None and not is_unlimited(user) and due > 0:
        charged = await _take(session, user, due, kind=CreditEntryKind.charge, job_id=job.id)
        if charged < due:
            logger.warning(
                "Job %s: %d credits could not be charged (balance)", job.id, due - charged
            )
    if user is not None and charged > 0:
        # M50: "Your balance is running low" (once per top-up).
        from app.services import email_service

        await email_service.queue_balance_low(session, user)
    return Settlement(held=held, cost=cost, charged=charged)


async def unsettled_job_ids(session: AsyncSession, *, limit: int = 200) -> Sequence[uuid.UUID]:
    """Finished jobs whose credits were not settled yet (a crash, a cancel, recovery)."""
    return list(
        await session.scalars(
            select(Job.id)
            .where(
                Job.status.in_((JobStatus.succeeded, JobStatus.failed)),
                Job.credits_settled_at.is_(None),
            )
            .order_by(Job.finished_at)
            .limit(limit)
        )
    )


async def ledger_sums(session: AsyncSession, user_id: uuid.UUID) -> tuple[int, int]:
    """The (monthly, lasting) sums of the user's ledger: what the cached balances must be."""
    rows = await session.execute(
        select(CreditEntry.bucket, func.coalesce(func.sum(CreditEntry.delta), 0))
        .where(CreditEntry.user_id == user_id)
        .group_by(CreditEntry.bucket)
    )
    sums = {bucket: int(total) for bucket, total in rows.all()}
    return sums.get(CreditBucket.monthly, 0), sums.get(CreditBucket.lasting, 0)
