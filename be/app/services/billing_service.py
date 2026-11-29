"""M42: plans, checkouts, subscriptions, and the webhook processor (CLAUDE.md §5 "Plans
and credits").

Every webhook is stored first (`billing_events`, unique per provider and event id), then
processed once. Both providers speak Paddle's format, so one processor applies them:

- `subscription.*`: our copy of the subscription follows (status through the state
  machine, the period, a scheduled cancellation). A new period expires the monthly
  credits left and grants the plan's; an upgrade grants the difference now; a downgrade
  waits for the renewal (`scheduled_plan_price_id`).
- A yearly subscription's credits are monthly too: the billing sweep grants them on the
  same day of every later month of its period (`grant_yearly_months`), the monthly
  credits left expiring first, while it gives access. Lasting credits never expire.
- `transaction.completed`: the transaction is recorded; a credit pack's credits are added.
- `transaction.payment_failed`: recorded as failed (the subscription's own event moves it
  to `past_due`).
- `adjustment.*` (an approved refund): the transaction is refunded; a pack's credits are
  taken back.

`users.plan_id` follows every change (`sync_user_plan`): an active or trialing
subscription's plan, a past-due one's for `BILLING_GRACE_DAYS`, otherwise Free (null).
"""

import calendar
import logging
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    BillingInterval,
    BillingProviderName,
    CheckoutStatus,
    CreditBucket,
    CreditEntryKind,
    EntitlementKey,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
)
from app.db.models.billing import (
    BillingCustomer,
    BillingEvent,
    BillingTransaction,
    CheckoutSession,
    CreditEntry,
    CreditPack,
    Plan,
    PlanPrice,
    Subscription,
)
from app.db.models.user import User
from app.errors import (
    BillingProviderError,
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
)
from app.providers.billing import BillingEvent as ProviderEvent
from app.providers.billing import (
    BillingProvider,
    CheckoutRequest,
    CheckoutStart,
    FakeBillingProvider,
    SignedWebhook,
    SubscriptionState,
    next_period_end,
)
from app.services import coupons, credits
from app.services.entitlements import FREE_PLAN_CODE, parse_entitlement
from app.services.state_machine import set_subscription_status

logger = logging.getLogger(__name__)

LIVE_STATUSES = (
    SubscriptionStatus.trialing,
    SubscriptionStatus.active,
    SubscriptionStatus.past_due,
    SubscriptionStatus.paused,
)
_ACCESS_STATUSES = (SubscriptionStatus.trialing, SubscriptionStatus.active)
_BILLING_LOCK_NAMESPACE = 17_172_052
_LONGEST_MONTH = timedelta(days=31)


def _required[T](value: T | None, what: str) -> T:
    if value is None:
        raise NotFoundError(f"{what} not found.")
    return value


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_time(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def monthly_credits_of(plan: Plan | None) -> int:
    if plan is None:
        return 0
    value = plan.entitlement(EntitlementKey.monthly_credits)
    return 0 if value is None else int(parse_entitlement(EntitlementKey.monthly_credits, value))


# --- The catalog -----------------------------------------------------------------------------


async def public_plans(session: AsyncSession) -> list[Plan]:
    """M43: archived plans are never offered again."""
    return list(
        await session.scalars(
            select(Plan).where(Plan.is_public, Plan.archived_at.is_(None)).order_by(Plan.sort)
        )
    )


async def active_packs(session: AsyncSession) -> list[CreditPack]:
    return list(
        await session.scalars(
            select(CreditPack).where(CreditPack.is_active).order_by(CreditPack.sort)
        )
    )


def external_price_id(item: PlanPrice | CreditPack, provider: BillingProviderName) -> str | None:
    value = item.provider_price_ids.get(provider.value)
    return str(value) if value else None


async def _item_by_external(
    session: AsyncSession, provider: BillingProviderName, external_id: str
) -> PlanPrice | CreditPack | None:
    price = await session.scalar(
        select(PlanPrice).where(PlanPrice.provider_price_ids[provider.value].astext == external_id)
    )
    if price is not None:
        return price
    return await session.scalar(
        select(CreditPack).where(
            CreditPack.provider_price_ids[provider.value].astext == external_id
        )
    )


async def grant_signup_credits(session: AsyncSession, user_id: uuid.UUID) -> None:
    """The Free plan's one-time credits for a new user (once)."""
    free = await session.scalar(select(Plan).where(Plan.code == FREE_PLAN_CODE))
    value = free.entitlement(EntitlementKey.one_time_credits) if free is not None else None
    amount = int(parse_entitlement(EntitlementKey.one_time_credits, value)) if value else 0
    already = await session.scalar(
        select(func.count()).where(
            CreditEntry.user_id == user_id, CreditEntry.kind == CreditEntryKind.grant_once
        )
    )
    if amount > 0 and not already:
        await credits.grant(
            session, user_id, amount, kind=CreditEntryKind.grant_once, note="Free plan"
        )


# --- Subscriptions and the user's plan ------------------------------------------------------


async def live_subscription(session: AsyncSession, user_id: uuid.UUID) -> Subscription | None:
    return await session.scalar(
        select(Subscription)
        .where(Subscription.user_id == user_id, Subscription.status.in_(LIVE_STATUSES))
        .order_by(Subscription.created_at.desc())
        .limit(1)
    )


def gives_access(subscription: Subscription, *, now: datetime, grace_days: int) -> bool:
    if subscription.status in _ACCESS_STATUSES:
        return True
    if subscription.status is SubscriptionStatus.past_due:
        since = subscription.past_due_since or now
        return now - since <= timedelta(days=grace_days)
    return False


async def sync_user_plan(
    session: AsyncSession, user_id: uuid.UUID, *, now: datetime, grace_days: int
) -> None:
    subscription = await live_subscription(session, user_id)
    plan_id = None
    if subscription is not None and gives_access(subscription, now=now, grace_days=grace_days):
        price = await session.get(PlanPrice, subscription.plan_price_id)
        plan_id = price.plan_id if price is not None else None
    user = await session.get(User, user_id)
    if user is not None and user.plan_id != plan_id:
        user.plan_id = plan_id
        logger.info("User %s plan is now %s", user_id, plan_id)


async def demote_expired_grace(session: AsyncSession, *, now: datetime, grace_days: int) -> int:
    """Past-due subscriptions beyond the grace period: their users fall back to Free."""
    cutoff = now - timedelta(days=grace_days)
    user_ids = list(
        await session.scalars(
            select(Subscription.user_id)
            .join(User, User.id == Subscription.user_id)
            .where(
                Subscription.status == SubscriptionStatus.past_due,
                Subscription.past_due_since < cutoff,
                User.plan_id.is_not(None),
            )
        )
    )
    for user_id in user_ids:
        await sync_user_plan(session, user_id, now=now, grace_days=grace_days)
    return len(user_ids)


def add_months(moment: datetime, months: int) -> datetime:
    """Pure: the same day of the month `months` later, at the same time; the month's last day
    when it is shorter (the 31st of January: the 28th or 29th of February, the 31st of
    March). Always counted from `moment`, so the day never drifts."""
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def credit_month_start(
    period_start: datetime, period_end: datetime, now: datetime
) -> datetime | None:
    """Pure: where the credit month `now` falls in began: the period's start, or the same day
    of a later month (`add_months`, in UTC). None outside the period. A period no longer
    than a month (a monthly one, also when it already has a yearly price) has only its
    start."""
    start, end, moment = (value.astimezone(UTC) for value in (period_start, period_end, now))
    if moment < start or moment >= end:
        return None
    if end - start <= _LONGEST_MONTH:
        return start
    months = (moment.year - start.year) * 12 + moment.month - start.month
    month_start = add_months(start, months)
    return month_start if month_start <= moment else add_months(start, months - 1)


def _month_start(subscription: Subscription, interval: BillingInterval, now: datetime) -> datetime:
    """This credit month's start: a yearly subscription's month, otherwise the period's."""
    if interval is BillingInterval.year:
        month_start = credit_month_start(
            subscription.current_period_start, subscription.current_period_end, now
        )
        if month_start is not None:
            return month_start
    return subscription.current_period_start


def credit_months_in(interval: BillingInterval) -> int:
    """Pure: the credit months a period of `interval` has (a yearly period is granted month
    by month)."""
    return 12 if interval is BillingInterval.year else 1


def credit_month_index(period_start: datetime, month_start: datetime) -> int:
    """Pure: which credit month of the period starting at `period_start` begins at
    `month_start` (0 for the period's own start; `add_months`, in UTC)."""
    start, moment = (value.astimezone(UTC) for value in (period_start, month_start))
    months = (moment.year - start.year) * 12 + moment.month - start.month
    while months > 0 and add_months(start, months) > moment:
        months -= 1
    return max(0, months)


def refund_coverage(
    index: int, months: int, refunded_before: Fraction, refunded_after: Fraction
) -> Fraction:
    """Pure (M52): how much of credit month `index` (of a period of `months`) a refund
    covers, 0 to 1. A refund pays back the end of the period first (its unused time), so a
    payment refunded from the share `refunded_before` to `refunded_after` covers the months
    from `months * (1 - refunded_after)` to `months * (1 - refunded_before)`. A monthly
    period (one month) is covered by exactly the share refunded."""
    low = months * (1 - min(Fraction(1), refunded_after))
    high = months * (1 - max(Fraction(0), refunded_before))
    overlap = min(Fraction(index + 1), high) - max(Fraction(index), low)
    return max(Fraction(0), min(Fraction(1), overlap))


def refunded_month_credits(
    granted: int,
    *,
    index: int,
    months: int,
    payment_usd: Decimal,
    refunded_before_usd: Decimal,
    refunded_after_usd: Decimal,
    period_paid_usd: Decimal,
) -> int:
    """Pure (M52): the credits a refund of one payment takes back from credit month `index`
    (of `months`), which granted `granted`: the share of the month the refund covers
    (`refund_coverage`), weighed by this payment's part of everything paid for the period
    (an upgrade's proration pays part of it), rounded down."""
    if payment_usd <= 0 or granted <= 0:
        return 0
    total = Fraction(payment_usd)
    covered = refund_coverage(
        index, months, Fraction(refunded_before_usd) / total, Fraction(refunded_after_usd) / total
    )
    paid = max(total, Fraction(period_paid_usd))
    return math.floor(granted * covered * total / paid)


async def _period_payments(
    session: AsyncSession, subscription_id: uuid.UUID, period_start: datetime
) -> list[BillingTransaction]:
    """M52: the payments that paid one period of a subscription (the first or renewal
    payment, an upgrade's proration), refunded ones included."""
    rows = await session.scalars(
        select(BillingTransaction).where(
            BillingTransaction.subscription_id == subscription_id,
            BillingTransaction.period_start == period_start,
            BillingTransaction.status.in_(_INVOICED),
            BillingTransaction.amount_usd > 0,
        )
    )
    return list(rows)


async def _interval_of(session: AsyncSession, price_id: uuid.UUID | None) -> BillingInterval:
    price = await session.get(PlanPrice, price_id) if price_id is not None else None
    return price.interval if price is not None else BillingInterval.month


async def _refunded_share_of_month(
    session: AsyncSession, subscription: Subscription, month_start: datetime
) -> Fraction:
    """M52: how much of the credit month starting at `month_start` the refunds of its
    period's payments cover (0 to 1); each payment weighs its share of what the period
    cost."""
    payments = await _period_payments(session, subscription.id, subscription.current_period_start)
    paid = sum((Fraction(payment.amount_usd) for payment in payments), Fraction(0))
    if paid <= 0 or not any(payment.refunded_usd > 0 for payment in payments):
        return Fraction(0)
    months = credit_months_in(await _interval_of(session, subscription.plan_price_id))
    index = credit_month_index(subscription.current_period_start, month_start)
    covered = sum(
        (
            refund_coverage(
                index,
                months,
                Fraction(0),
                Fraction(payment.refunded_usd) / Fraction(payment.amount_usd),
            )
            * Fraction(payment.amount_usd)
            / paid
            for payment in payments
        ),
        Fraction(0),
    )
    return min(Fraction(1), covered)


async def _granted_this_month(session: AsyncSession, subscription: Subscription) -> int:
    """The credit month's grant (the latest one with a `period_start` in this period: the
    period's start, or a later month of a yearly period) plus the upgrade grants since it (no
    `period_start`). Anchored on the grant entry, not on the period's start: `created_at` is
    the transaction's time, which can be earlier than a provider's start."""
    month_grant = await session.scalar(
        select(CreditEntry)
        .where(
            CreditEntry.subscription_id == subscription.id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start >= subscription.current_period_start,
        )
        .order_by(CreditEntry.period_start.desc())
        .limit(1)
    )
    if month_grant is None:
        return 0
    upgrades = await session.scalar(
        select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
            CreditEntry.subscription_id == subscription.id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start.is_(None),
            CreditEntry.created_at >= month_grant.created_at,
        )
    )
    return month_grant.delta + int(upgrades or 0)


async def _grant_period(
    session: AsyncSession,
    subscription: Subscription,
    plan: Plan,
    *,
    month_start: datetime | None = None,
) -> bool:
    """A new credit month (by default the period's start): the monthly credits left expire,
    the plan's are granted, once per month (checked here under the subscription's row lock,
    and by the unique index `uq_credit_entries_grant_period`). Returns whether it granted."""
    if subscription.status not in _ACCESS_STATUSES:
        return False
    period_start = month_start or subscription.current_period_start
    exists = await session.scalar(
        select(func.count()).where(
            CreditEntry.subscription_id == subscription.id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start == period_start,
        )
    )
    if exists:
        return False
    # M52: a month a refund covered (a refunded yearly payment's later months) grants only
    # what was not refunded, and still records the month (a grant of 0), so it is never
    # granted again.
    covered = await _refunded_share_of_month(session, subscription, period_start)
    amount = math.floor(monthly_credits_of(plan) * (1 - covered))
    await credits.expire_monthly(session, subscription.user_id, subscription_id=subscription.id)
    await credits.grant(
        session,
        subscription.user_id,
        amount,
        kind=CreditEntryKind.grant_monthly,
        bucket=CreditBucket.monthly,
        subscription_id=subscription.id,
        period_start=period_start,
        note=f"{plan.code} plan" + (" (refunded)" if covered else ""),
        is_zero_kept=covered > 0,
    )
    return True


async def yearly_months_due(session: AsyncSession, *, now: datetime) -> list[uuid.UUID]:
    """The yearly subscriptions giving access whose credit month at `now` is a later month of
    the period (the period's own start is granted by its webhook) and not granted yet."""
    rows = await session.execute(
        select(Subscription.id, Subscription.current_period_start, Subscription.current_period_end)
        .join(PlanPrice, PlanPrice.id == Subscription.plan_price_id)
        .where(
            PlanPrice.interval == BillingInterval.year,
            Subscription.status.in_(_ACCESS_STATUSES),
            Subscription.current_period_start < now,
            Subscription.current_period_end > now,
        )
    )
    due: dict[uuid.UUID, datetime] = {}
    for subscription_id, period_start, period_end in rows.all():
        month_start = credit_month_start(period_start, period_end, now)
        if month_start is not None and month_start > period_start:
            due[subscription_id] = month_start
    if not due:
        return []
    granted = await session.execute(
        select(CreditEntry.subscription_id, CreditEntry.period_start).where(
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.subscription_id.in_(list(due)),
            CreditEntry.period_start.is_not(None),
        )
    )
    done = {(row.subscription_id, row.period_start) for row in granted.all()}
    return [item for item, month_start in due.items() if (item, month_start) not in done]


async def grant_yearly_month(
    session: AsyncSession, subscription_id: uuid.UUID, *, now: datetime
) -> bool:
    """One yearly subscription's monthly credits for the credit month `now` is in, unless
    already granted: under the subscription's row lock (the webhook path takes it too), in
    the caller's transaction. Nothing for a subscription that no longer gives access (paused,
    past due, canceled), outside its period, or no longer yearly. Does not commit."""
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.id == subscription_id)
        .with_for_update(of=Subscription)
        .execution_options(populate_existing=True)
    )
    if subscription is None or subscription.status not in _ACCESS_STATUSES:
        return False
    price = await session.get(PlanPrice, subscription.plan_price_id)
    if price is None or price.interval is not BillingInterval.year:
        return False
    month_start = credit_month_start(
        subscription.current_period_start, subscription.current_period_end, now
    )
    if month_start is None or month_start <= subscription.current_period_start:
        return False
    granted = await _grant_period(
        session, subscription, await _plan_of(session, price.id), month_start=month_start
    )
    if granted:
        logger.info(
            "Granted the monthly credits of yearly subscription %s for the month from %s",
            subscription.id,
            month_start.isoformat(),
        )
    return granted


async def grant_yearly_months(
    sessionmaker: async_sessionmaker[AsyncSession], *, now: datetime | None = None
) -> int:
    """The billing sweep's step: every yearly subscription due a month's credits gets them,
    one transaction each (a failure rolls its expiry and grant back together; the next sweep
    tries again). Returns how many were granted."""
    moment = now or _now()
    async with sessionmaker() as session:
        due = await yearly_months_due(session, now=moment)
    granted = 0
    for subscription_id in due:
        try:
            async with sessionmaker() as session:
                if await grant_yearly_month(session, subscription_id, now=moment):
                    granted += 1
                await session.commit()
        except Exception:
            logger.exception(
                "Could not grant the monthly credits of subscription %s", subscription_id
            )
    return granted


async def _grant_upgrade(session: AsyncSession, subscription: Subscription, plan: Plan) -> None:
    """An upgrade inside a credit month: the new plan's monthly credits less those granted
    this month."""
    difference = monthly_credits_of(plan) - await _granted_this_month(session, subscription)
    if difference > 0 and subscription.status in _ACCESS_STATUSES:
        await credits.grant(
            session,
            subscription.user_id,
            difference,
            kind=CreditEntryKind.grant_monthly,
            bucket=CreditBucket.monthly,
            subscription_id=subscription.id,
            note=f"upgrade to {plan.code}",
        )


async def _plan_of(session: AsyncSession, price_id: uuid.UUID) -> Plan:
    price = await session.get(PlanPrice, price_id)
    if price is None:
        raise NotFoundError("Price not found.")
    plan = await session.get(Plan, price.plan_id)
    if plan is None:
        raise NotFoundError("Plan not found.")
    return plan


# --- The webhook processor --------------------------------------------------------------------


class WebhookRejectedError(Exception):
    """A webhook we cannot apply (logged on its event row)."""


async def _ensure_customer(
    session: AsyncSession, provider: BillingProviderName, user_id: uuid.UUID, external_id: str
) -> None:
    await session.execute(
        insert(BillingCustomer)
        .values(id=uuid.uuid4(), user_id=user_id, provider=provider, external_id=external_id)
        .on_conflict_do_nothing()
    )


async def _user_for(
    session: AsyncSession, provider: BillingProviderName, data: Mapping[str, Any]
) -> uuid.UUID:
    custom = data.get("custom_data") or {}
    user_id = custom.get("user_id")
    if user_id:
        try:
            found = await session.get(User, uuid.UUID(str(user_id)))
        except ValueError:
            found = None
        if found is not None:
            return found.id
    customer_id = data.get("customer_id")
    if customer_id:
        owner = await session.scalar(
            select(BillingCustomer.user_id).where(
                BillingCustomer.provider == provider,
                BillingCustomer.external_id == str(customer_id),
            )
        )
        if owner is not None:
            return owner
    subscription_id = data.get("subscription_id")
    if subscription_id:
        owner = await session.scalar(
            select(Subscription.user_id).where(
                Subscription.provider == provider,
                Subscription.external_id == str(subscription_id),
            )
        )
        if owner is not None:
            return owner
    raise WebhookRejectedError("The event names no user we know.")


def _first_price(data: Mapping[str, Any]) -> str:
    items = data.get("items") or []
    try:
        return str(items[0]["price"]["id"])
    except (IndexError, KeyError, TypeError):
        raise WebhookRejectedError("The event has no price.") from None


async def _apply_subscription(
    session: AsyncSession,
    provider: BillingProviderName,
    data: Mapping[str, Any],
    *,
    now: datetime,
    grace_days: int,
) -> None:
    external_id = str(data["id"])
    item = await _item_by_external(session, provider, _first_price(data))
    if not isinstance(item, PlanPrice):
        raise WebhookRejectedError("The subscription's price is not a plan price.")
    status = SubscriptionStatus(str(data["status"]))
    period = data.get("current_billing_period") or {}
    starts = _parse_time(period["starts_at"]) if period.get("starts_at") else now
    ends = _parse_time(period["ends_at"]) if period.get("ends_at") else starts
    scheduled = data.get("scheduled_change") or {}
    cancel_at_end = scheduled.get("action") == "cancel"
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.provider == provider, Subscription.external_id == external_id)
        .with_for_update(of=Subscription)
    )
    if subscription is None:
        user_id = await _user_for(session, provider, data)
        if data.get("customer_id"):
            await _ensure_customer(session, provider, user_id, str(data["customer_id"]))
        subscription = Subscription(
            user_id=user_id,
            provider=provider,
            external_id=external_id,
            plan_price_id=item.id,
            status=status,
            current_period_start=starts,
            current_period_end=ends,
            cancel_at_period_end=cancel_at_end,
            past_due_since=now if status is SubscriptionStatus.past_due else None,
            canceled_at=now if status is SubscriptionStatus.canceled else None,
        )
        session.add(subscription)
        await session.flush()
        await _link_first_payment(session, provider, subscription, data)
        await _grant_period(session, subscription, await _plan_of(session, item.id))
        await sync_user_plan(session, user_id, now=now, grace_days=grace_days)
        return
    await _link_first_payment(session, provider, subscription, data)
    is_new_period = starts > subscription.current_period_start
    old_plan = await _plan_of(session, subscription.plan_price_id)
    new_plan = await _plan_of(session, item.id)
    try:
        set_subscription_status(subscription, status)
    except InvalidTransitionError as error:
        raise WebhookRejectedError(error.message) from None
    subscription.cancel_at_period_end = cancel_at_end
    if status is SubscriptionStatus.past_due:
        subscription.past_due_since = subscription.past_due_since or now
    else:
        subscription.past_due_since = None
    if status is SubscriptionStatus.canceled:
        subscription.canceled_at = subscription.canceled_at or now
    if is_new_period:
        subscription.current_period_start = starts
        subscription.current_period_end = ends
        subscription.plan_price_id = item.id
        subscription.scheduled_plan_price_id = None
        # M52: Paddle moves a subscription to its next period before it charges it; the
        # period's credits come with its payment (here when the payment came first, else
        # when it comes: `_grant_paid_period`).
        if await _is_period_paid(session, subscription):
            await _grant_period(session, subscription, new_plan)
    elif item.id != subscription.plan_price_id:
        if item.id == subscription.scheduled_plan_price_id:
            # A downgrade Paddle already holds: it applies at the renewal.
            pass
        else:
            subscription.plan_price_id = item.id
            subscription.scheduled_plan_price_id = None
            if monthly_credits_of(new_plan) > monthly_credits_of(old_plan):
                await _grant_upgrade(session, subscription, new_plan)
    elif status in _ACCESS_STATUSES and await _is_period_paid(session, subscription):
        # Back from past due or paused: this credit month's credits if never granted (a
        # yearly subscription: the month it is back in). M52: only once the period is paid.
        await _grant_period(
            session,
            subscription,
            new_plan,
            month_start=_month_start(subscription, item.interval, now),
        )
    subscription.current_period_end = max(subscription.current_period_end, ends)
    await sync_user_plan(session, subscription.user_id, now=now, grace_days=grace_days)


async def _is_period_paid(session: AsyncSession, subscription: Subscription) -> bool:
    """M52: whether a payment of the subscription's current period went through."""
    paid = await session.scalar(
        select(func.count()).where(
            BillingTransaction.subscription_id == subscription.id,
            BillingTransaction.period_start == subscription.current_period_start,
            BillingTransaction.status.in_(_INVOICED),
        )
    )
    return bool(paid)


async def _grant_paid_period(session: AsyncSession, transaction: BillingTransaction) -> None:
    """M52: a renewal's credits, granted when its payment completes (Paddle's
    `subscription.updated` with the new period comes first and grants nothing while the
    period is unpaid; a failed charge leaves the subscription past due without them)."""
    if transaction.subscription_id is None or transaction.period_start is None:
        return
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.id == transaction.subscription_id)
        .with_for_update(of=Subscription)
    )
    if subscription is None or subscription.current_period_start != transaction.period_start:
        return
    await _grant_period(session, subscription, await _plan_of(session, subscription.plan_price_id))


async def _link_first_payment(
    session: AsyncSession,
    provider: BillingProviderName,
    subscription: Subscription,
    data: Mapping[str, Any],
) -> None:
    """M52: Paddle sends a checkout's `transaction.completed` and `subscription.created`
    in either order; a payment stored before its subscription existed is linked when
    `subscription.created` (which names it in `transaction_id`) is applied."""
    if not data.get("transaction_id"):
        return
    transaction = await session.scalar(
        select(BillingTransaction)
        .where(
            BillingTransaction.provider == provider,
            BillingTransaction.external_id == str(data["transaction_id"]),
            BillingTransaction.user_id == subscription.user_id,
        )
        .with_for_update(of=BillingTransaction)
    )
    if transaction is not None and transaction.subscription_id is None:
        transaction.subscription_id = subscription.id


def _amount_usd(data: Mapping[str, Any]) -> Decimal:
    totals = (data.get("details") or {}).get("totals") or {}
    try:
        return (Decimal(str(totals.get("total", "0"))) / 100).quantize(Decimal("0.01"))
    except ArithmeticError:
        return Decimal(0)


async def _apply_transaction(
    session: AsyncSession,
    provider: BillingProviderName,
    data: Mapping[str, Any],
    *,
    status: TransactionStatus,
    now: datetime,
) -> None:
    external_id = str(data["id"])
    user_id = await _user_for(session, provider, data)
    if data.get("customer_id"):
        await _ensure_customer(session, provider, user_id, str(data["customer_id"]))
    item = await _item_by_external(session, provider, _first_price(data))
    if item is None:
        raise WebhookRejectedError("The transaction's price is not in the catalog.")
    custom = data.get("custom_data") or {}
    checkout_id = custom.get("checkout_session_id")
    if checkout_id:
        try:
            checkout = await session.get(CheckoutSession, uuid.UUID(str(checkout_id)))
        except ValueError:
            checkout = None
        # M52: Paddle's overlay lets the buyer try another card on the same transaction, so
        # a failed checkout still completes when a later attempt is paid.
        if checkout is not None and (
            checkout.status is CheckoutStatus.open
            or (checkout.status is CheckoutStatus.failed and status is TransactionStatus.completed)
        ):
            checkout.status = (
                CheckoutStatus.completed
                if status is TransactionStatus.completed
                else CheckoutStatus.failed
            )
            checkout.completed_at = now
            # M43: a coupon counts once, when its checkout completes.
            if checkout.status is CheckoutStatus.completed and checkout.coupon_id is not None:
                await coupons.count_use(session, checkout.coupon_id)
    transaction = await session.scalar(
        select(BillingTransaction)
        .where(
            BillingTransaction.provider == provider,
            BillingTransaction.external_id == external_id,
        )
        .with_for_update(of=BillingTransaction)
    )
    subscription_id = None
    if data.get("subscription_id"):
        subscription_id = await session.scalar(
            select(Subscription.id).where(
                Subscription.provider == provider,
                Subscription.external_id == str(data["subscription_id"]),
            )
        )
    is_pack = isinstance(item, CreditPack)
    was_completed = transaction is not None and transaction.status is TransactionStatus.completed
    billing_period = data.get("billing_period") or {}
    period_start = (
        _parse_time(billing_period["starts_at"])
        if billing_period.get("starts_at") and not is_pack
        else None
    )
    if transaction is None:
        transaction = BillingTransaction(
            user_id=user_id,
            provider=provider,
            external_id=external_id,
            kind=TransactionKind.credit_pack if is_pack else TransactionKind.subscription,
            status=status,
            amount_usd=_amount_usd(data),
            currency=str(data.get("currency_code") or "USD"),
            subscription_id=subscription_id,
            plan_price_id=None if is_pack else item.id,
            credit_pack_id=item.id if is_pack else None,
            credits=item.credits if isinstance(item, CreditPack) else None,
            invoice_url=data.get("invoice_url"),
            billed_at=_parse_time(data["billed_at"]) if data.get("billed_at") else now,
            period_start=period_start,
        )
        session.add(transaction)
        await session.flush()
    else:
        if transaction.status is TransactionStatus.failed:
            # M52: only a failed attempt changes (a later card paid it); a paid or refunded
            # payment never goes back to failed, whatever order Paddle's events arrive in.
            transaction.status = status
        transaction.period_start = transaction.period_start or period_start
    if not is_pack and status is TransactionStatus.completed and not was_completed:
        await _grant_paid_period(session, transaction)
    if isinstance(item, CreditPack) and status is TransactionStatus.completed and not was_completed:
        await credits.grant(
            session,
            user_id,
            item.credits,
            kind=CreditEntryKind.purchase,
            transaction_id=transaction.id,
            note=item.code,
        )


async def _apply_refund(
    session: AsyncSession, provider: BillingProviderName, data: Mapping[str, Any]
) -> None:
    if data.get("action") != "refund" or data.get("status") != "approved":
        return
    transaction = await session.scalar(
        select(BillingTransaction)
        .where(
            BillingTransaction.provider == provider,
            BillingTransaction.external_id == str(data.get("transaction_id")),
        )
        .with_for_update(of=BillingTransaction)
    )
    if transaction is None:
        raise WebhookRejectedError("The refund names no transaction we know.")
    # M52: one refund (a Paddle adjustment) is applied once, however often it arrives
    # (`adjustment.created` and `adjustment.updated` can both say `approved`).
    adjustment_id = str(data.get("id") or "")
    if adjustment_id and adjustment_id in transaction.refund_adjustment_ids:
        return
    if transaction.status is TransactionStatus.refunded:
        return
    remaining = transaction.amount_usd - transaction.refunded_usd
    amount = remaining
    if data.get("type") == "partial":
        amount = min(remaining, _amount_usd({"details": {"totals": data.get("totals") or {}}}))
    if amount <= 0:
        return
    refunded_before = transaction.refunded_usd
    transaction.refunded_usd += amount
    if adjustment_id:
        transaction.refund_adjustment_ids = [*transaction.refund_adjustment_ids, adjustment_id]
    transaction.refund_requested_at = None
    transaction.status = (
        TransactionStatus.refunded
        if transaction.refunded_usd >= transaction.amount_usd
        else TransactionStatus.partially_refunded
    )
    if transaction.user_id is None:
        return
    removed = 0
    if transaction.kind is TransactionKind.credit_pack and transaction.credits:
        # M43: the pack's credits in proportion to the amount refunded, taken back only
        # from the lasting bucket (what was spent stays spent). M52: never the credits the
        # user was given (gifts, grants), which count as spent last.
        share = (
            transaction.credits
            if transaction.amount_usd <= 0
            else math.ceil(transaction.credits * amount / transaction.amount_usd)
        )
        removed = await credits.deduct_lasting(
            session,
            transaction.user_id,
            share,
            kind=CreditEntryKind.refund,
            keep_given=True,
            transaction_id=transaction.id,
        )
    elif transaction.kind is TransactionKind.subscription:
        removed = await _take_back_period_credits(session, transaction, amount, refunded_before)
    if removed > 0:
        # M50 email and M51 notification (imported here: the email service reads balances).
        from app.services import email_service

        await email_service.queue_credits_removed(
            session,
            transaction,
            removed,
            amount_usd=amount,
            refund_key=adjustment_id or f"{refunded_before}-{transaction.refunded_usd}",
        )


async def _take_back_period_credits(
    session: AsyncSession,
    transaction: BillingTransaction,
    amount: Decimal,
    refunded_before: Decimal,
) -> int:
    """M52: a refunded subscription payment takes back the unused credits of the credit
    month it paid for: the share the refund covers (a partial refund the same share, rounded
    down; a yearly payment's refund only the months it covers, from the period's end), of the
    credits granted that month, weighed by this payment's part of what the period cost (an
    upgrade's proration pays part of it). Only from the monthly bucket and only what is free
    (`credits.deduct_monthly`). Earlier months' credits have expired: nothing is taken for
    them. Returns the credits taken."""
    if (
        transaction.subscription_id is None
        or transaction.period_start is None
        or transaction.user_id is None
        or transaction.amount_usd <= 0
    ):
        return 0
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.id == transaction.subscription_id)
        .with_for_update(of=Subscription)
    )
    if subscription is None:
        return 0
    # The user's latest credit month: the only one whose credits can still be unused.
    month_grant = await session.scalar(
        select(CreditEntry)
        .where(
            CreditEntry.user_id == transaction.user_id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start.is_not(None),
        )
        .order_by(CreditEntry.period_start.desc())
        .limit(1)
    )
    if (
        month_grant is None
        or month_grant.period_start is None
        or month_grant.subscription_id != subscription.id
    ):
        return 0
    interval = await _interval_of(session, transaction.plan_price_id)
    period_end = next_period_end(transaction.period_start, interval)
    if not transaction.period_start <= month_grant.period_start < period_end:
        return 0
    months = credit_months_in(interval)
    index = credit_month_index(transaction.period_start, month_grant.period_start)
    upgrades = await session.scalar(
        select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
            CreditEntry.subscription_id == subscription.id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start.is_(None),
            CreditEntry.created_at >= month_grant.created_at,
        )
    )
    granted = month_grant.delta + int(upgrades or 0)
    payments = await _period_payments(session, subscription.id, transaction.period_start)
    wanted = refunded_month_credits(
        granted,
        index=index,
        months=months,
        payment_usd=transaction.amount_usd,
        refunded_before_usd=refunded_before,
        refunded_after_usd=refunded_before + amount,
        period_paid_usd=sum((payment.amount_usd for payment in payments), Decimal(0)),
    )
    return await credits.deduct_monthly(
        session,
        transaction.user_id,
        wanted,
        kind=CreditEntryKind.refund,
        transaction_id=transaction.id,
        subscription_id=subscription.id,
        note="refund",
    )


async def process_event(
    session: AsyncSession,
    provider: BillingProviderName,
    event: ProviderEvent,
    *,
    grace_days: int,
) -> None:
    now = event.occurred_at
    kind = event.event_type
    if kind.startswith("subscription."):
        await _apply_subscription(session, provider, event.data, now=now, grace_days=grace_days)
    elif kind == "transaction.completed":
        await _apply_transaction(
            session, provider, event.data, status=TransactionStatus.completed, now=now
        )
    elif kind == "transaction.payment_failed":
        await _apply_transaction(
            session, provider, event.data, status=TransactionStatus.failed, now=now
        )
    elif kind.startswith("adjustment."):
        await _apply_refund(session, provider, event.data)
    else:
        logger.info("Billing event %s stored, not applied", kind)


@dataclass(frozen=True)
class WebhookResult:
    is_duplicate: bool
    error: str | None = None


async def lock_billing(session: AsyncSession, provider: BillingProviderName) -> None:
    """M52: serialise everything that applies the provider's state (webhooks, a
    subscription read back after an action, the admin's actions) until the transaction
    ends. Paddle sends `subscription.created`, `subscription.activated`, and
    `transaction.completed` of one checkout within milliseconds: without it two of them
    both found no subscription and both inserted it (one answered 500). An advisory lock,
    taken before any row lock, so the paths cannot deadlock."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:provider))"),
        {"namespace": _BILLING_LOCK_NAMESPACE, "provider": provider.value},
    )


async def handle_webhook(
    session: AsyncSession,
    billing: BillingProvider,
    headers: Mapping[str, str],
    body: bytes,
    *,
    grace_days: int,
    now: datetime | None = None,
) -> WebhookResult:
    """Verify (raises `WebhookSignatureError`), store once, process once. Does not commit:
    the caller commits the event and its effects together."""
    event = billing.verify_webhook(headers, body, now=now or _now())
    await lock_billing(session, billing.name)
    stored_id = await session.scalar(
        insert(BillingEvent)
        .values(
            id=uuid.uuid4(),
            provider=billing.name,
            event_id=event.event_id,
            event_type=event.event_type,
            payload={"data": event.data, "occurred_at": event.occurred_at.isoformat()},
        )
        .on_conflict_do_nothing()
        .returning(BillingEvent.id)
    )
    if stored_id is None:
        return WebhookResult(is_duplicate=True)
    stored = _required(await session.get(BillingEvent, stored_id), "Billing event")
    try:
        async with session.begin_nested():
            await process_event(session, billing.name, event, grace_days=grace_days)
    except (WebhookRejectedError, KeyError, ValueError) as error:
        message = str(error) or type(error).__name__
        logger.warning("Billing event %s not applied: %s", event.event_id, message)
        stored.error_message = message
        stored.processed_at = _now()
        return WebhookResult(is_duplicate=False, error=message)
    stored.processed_at = _now()
    return WebhookResult(is_duplicate=False)


async def deliver(
    session: AsyncSession,
    billing: BillingProvider,
    webhooks: Sequence[SignedWebhook],
    *,
    grace_days: int,
) -> None:
    """The fake provider's webhooks, through the same path as Paddle's."""
    for webhook in webhooks:
        await handle_webhook(session, billing, webhook.headers, webhook.body, grace_days=grace_days)


async def deliver_for(
    session: AsyncSession,
    billing: BillingProvider,
    subscription: Subscription,
    webhooks: Sequence[SignedWebhook],
    *,
    grace_days: int,
) -> None:
    """M52: after a change of `subscription`, its webhooks (the fake's, in process), then the
    provider's own copy of it (Paddle: read back at once, since its webhook arrives a moment
    after the answer), applied like a webhook, so the page shows the change at once. The
    webhook that follows finds nothing left to change."""
    await deliver(session, billing, webhooks, grace_days=grace_days)
    try:
        snapshot = await billing.subscription_snapshot(subscription.external_id)
    except BillingProviderError as error:
        # The change went through; its webhook brings the new state a little later.
        logger.warning("Could not read subscription %s back: %s", subscription.id, error)
        return
    if snapshot is not None:
        await lock_billing(session, billing.name)
        await _apply_subscription(
            session, billing.name, snapshot, now=datetime.now(UTC), grace_days=grace_days
        )


# --- What customers do ------------------------------------------------------------------------


async def start_checkout(
    session: AsyncSession,
    billing: BillingProvider,
    user: User,
    *,
    plan_price_id: uuid.UUID | None,
    credit_pack_id: uuid.UUID | None,
    coupon_code: str | None = None,
) -> tuple[CheckoutSession, CheckoutStart]:
    """A checkout for a plan price (no live subscription yet) or a credit pack. Does not
    commit."""
    if (plan_price_id is None) == (credit_pack_id is None):
        raise InvalidInputError("Choose a plan price or a credit pack.")
    item: PlanPrice | CreditPack | None
    plan: Plan | None = None
    if plan_price_id is not None:
        item = await session.get(PlanPrice, plan_price_id)
        if item is None or not item.is_active:
            raise NotFoundError("Price not found.")
        plan = await _plan_of(session, item.id)
        if not plan.is_public or plan.archived_at is not None:
            raise NotFoundError("Price not found.")
        if await live_subscription(session, user.id) is not None:
            raise InvalidTransitionError(
                "You already have a plan; change it instead.", {"reason": "has_subscription"}
            )
    else:
        item = await session.get(CreditPack, _required(credit_pack_id, "Credit pack"))
        if item is None or not item.is_active:
            raise NotFoundError("Credit pack not found.")
    external = external_price_id(item, billing.name)
    if external is None:
        raise InvalidTransitionError(
            "This price is not set up with the payment provider yet.",
            {"reason": "price_not_configured"},
        )
    coupon = (
        await coupons.usable_coupon(session, coupon_code, item, plan=plan, provider=billing.name)
        if coupon_code and coupon_code.strip()
        else None
    )
    checkout = CheckoutSession(
        user_id=user.id,
        provider=billing.name,
        status=CheckoutStatus.open,
        plan_price_id=plan_price_id,
        credit_pack_id=credit_pack_id,
        coupon_id=coupon.id if coupon is not None else None,
        amount_usd=coupons.discounted(item.amount_usd, coupon) if coupon is not None else None,
    )
    session.add(checkout)
    await session.flush()
    customer = await session.scalar(
        select(BillingCustomer.external_id).where(
            BillingCustomer.user_id == user.id, BillingCustomer.provider == billing.name
        )
    )
    start = await billing.start_checkout(
        CheckoutRequest(
            session_id=checkout.id,
            user_id=user.id,
            email=user.email,
            price_external_id=external,
            customer_external_id=customer,
            discount_external_id=(
                coupon.provider_discount_ids.get(billing.name.value) if coupon else None
            ),
        )
    )
    return checkout, start


async def get_checkout(
    session: AsyncSession, user: User, checkout_id: uuid.UUID
) -> tuple[CheckoutSession, PlanPrice | None, CreditPack | None]:
    checkout = await session.get(CheckoutSession, checkout_id)
    if checkout is None or checkout.user_id != user.id:
        raise NotFoundError("Checkout not found.")
    price = await session.get(PlanPrice, checkout.plan_price_id) if checkout.plan_price_id else None
    pack = (
        await session.get(CreditPack, checkout.credit_pack_id) if checkout.credit_pack_id else None
    )
    return checkout, price, pack


type FakeOutcome = Literal["succeeds", "declined", "needs_verification"]


async def complete_fake_checkout(
    session: AsyncSession,
    billing: FakeBillingProvider,
    user: User,
    checkout_id: uuid.UUID,
    outcome: FakeOutcome,
    *,
    grace_days: int,
) -> CheckoutSession:
    """The fake checkout page's buttons: the webhooks Paddle would send. Does not commit."""
    checkout, price, pack = await get_checkout(session, user, checkout_id)
    if checkout.status is not CheckoutStatus.open:
        raise InvalidTransitionError("This checkout is already finished.", {"reason": "finished"})
    now = _now()
    customer = (
        await session.scalar(
            select(BillingCustomer.external_id).where(
                BillingCustomer.user_id == user.id, BillingCustomer.provider == billing.name
            )
        )
        or f"ctm_fake_{uuid.uuid4().hex[:20]}"
    )
    custom = {"checkout_session_id": str(checkout.id), "user_id": str(user.id)}
    item: PlanPrice | CreditPack = price if price is not None else _required(pack, "Credit pack")
    external = _required(external_price_id(item, billing.name), "Provider price")
    transaction_id = f"txn_fake_{uuid.uuid4().hex[:20]}"
    webhooks: list[SignedWebhook] = []
    subscription_external = None
    if outcome == "succeeds" and isinstance(item, PlanPrice):
        subscription_external = f"sub_fake_{uuid.uuid4().hex[:20]}"
        state = SubscriptionState(
            external_id=subscription_external,
            customer_external_id=customer,
            price_external_id=external,
            status=SubscriptionStatus.active.value,
            period_start=now,
            period_end=next_period_end(now, item.interval),
            cancel_at_period_end=False,
            custom_data=custom,
        )
        webhooks.append(
            billing.signed("subscription.created", billing.subscription_data(state), now=now)
        )
    webhooks.append(
        billing.signed(
            "transaction.completed" if outcome == "succeeds" else "transaction.payment_failed",
            billing.transaction_data(
                transaction_id=transaction_id,
                status="completed" if outcome == "succeeds" else "past_due",
                customer_id=customer,
                price_external_id=external,
                amount_usd=(
                    checkout.amount_usd if checkout.amount_usd is not None else item.amount_usd
                ),
                custom_data=custom,
                subscription_id=subscription_external,
                now=now,
                period=(
                    (now, next_period_end(now, item.interval))
                    if subscription_external is not None and isinstance(item, PlanPrice)
                    else None
                ),
            ),
            now=now,
        )
    )
    await deliver(session, billing, webhooks, grace_days=grace_days)
    await session.refresh(checkout)
    return checkout


def _state(subscription: Subscription, customer: str, price_external: str) -> SubscriptionState:
    return SubscriptionState(
        external_id=subscription.external_id,
        customer_external_id=customer,
        price_external_id=price_external,
        status=subscription.status.value,
        period_start=subscription.current_period_start,
        period_end=subscription.current_period_end,
        cancel_at_period_end=subscription.cancel_at_period_end,
        custom_data={"user_id": str(subscription.user_id)},
    )


async def subscription_state(
    session: AsyncSession, billing: BillingProvider, subscription: Subscription
) -> SubscriptionState:
    customer = (
        await session.scalar(
            select(BillingCustomer.external_id).where(
                BillingCustomer.user_id == subscription.user_id,
                BillingCustomer.provider == billing.name,
            )
        )
        or ""
    )
    price = _required(await session.get(PlanPrice, subscription.plan_price_id), "Price")
    return _state(subscription, customer, external_price_id(price, billing.name) or "")


async def _own_live_subscription(
    session: AsyncSession, billing: BillingProvider, user: User
) -> Subscription:
    subscription = await live_subscription(session, user.id)
    if subscription is None or subscription.provider is not billing.name:
        raise InvalidTransitionError("You have no plan to change.", {"reason": "no_subscription"})
    return subscription


async def change_plan(
    session: AsyncSession,
    billing: BillingProvider,
    user: User,
    plan_price_id: uuid.UUID,
    *,
    grace_days: int,
) -> Literal["now", "at_period_end"]:
    """An upgrade (more monthly credits, or the same plan yearly) applies now; a downgrade
    at the period's end. Does not commit."""
    subscription = await _own_live_subscription(session, billing, user)
    price = await session.get(PlanPrice, plan_price_id)
    if price is None or not price.is_active:
        raise NotFoundError("Price not found.")
    return await change_subscription_plan(
        session, billing, subscription, price, grace_days=grace_days
    )


async def change_subscription_plan(
    session: AsyncSession,
    billing: BillingProvider,
    subscription: Subscription,
    price: PlanPrice,
    *,
    grace_days: int,
) -> Literal["now", "at_period_end"]:
    """M43: the plan change itself (the customer's, or an admin's). Does not commit.

    M52: the current price again while a downgrade waits keeps the plan: Paddle has already
    switched the subscription's items to the lower price (billed from the renewal), so it is
    switched back the same way, without a charge."""
    is_keeping = (
        price.id == subscription.plan_price_id and subscription.scheduled_plan_price_id is not None
    )
    if price.id == subscription.plan_price_id and not is_keeping:
        raise InvalidTransitionError("This is already your plan.", {"reason": "same_plan"})
    external = external_price_id(price, billing.name)
    if external is None:
        raise InvalidTransitionError(
            "This price is not set up with the payment provider yet.",
            {"reason": "price_not_configured"},
        )
    if is_keeping:
        subscription.scheduled_plan_price_id = None
        state = await subscription_state(session, billing, subscription)
        await deliver_for(
            session,
            billing,
            subscription,
            await billing.change_plan(state, external, immediately=False),
            grace_days=grace_days,
        )
        return "now"
    current_plan = await _plan_of(session, subscription.plan_price_id)
    new_plan = await _plan_of(session, price.id)
    is_upgrade = monthly_credits_of(new_plan) > monthly_credits_of(current_plan) or (
        new_plan.id == current_plan.id and price.interval is BillingInterval.year
    )
    state = await subscription_state(session, billing, subscription)
    if is_upgrade:
        subscription.scheduled_plan_price_id = None
        await deliver_for(
            session,
            billing,
            subscription,
            await billing.change_plan(state, external, immediately=True),
            grace_days=grace_days,
        )
        return "now"
    subscription.scheduled_plan_price_id = price.id
    await deliver_for(
        session,
        billing,
        subscription,
        await billing.change_plan(state, external, immediately=False),
        grace_days=grace_days,
    )
    return "at_period_end"


async def cancel(
    session: AsyncSession, billing: BillingProvider, user: User, *, grace_days: int
) -> None:
    subscription = await _own_live_subscription(session, billing, user)
    if subscription.cancel_at_period_end:
        return
    state = await subscription_state(session, billing, subscription)
    await deliver_for(
        session, billing, subscription, await billing.cancel(state), grace_days=grace_days
    )


async def resume(
    session: AsyncSession, billing: BillingProvider, user: User, *, grace_days: int
) -> None:
    subscription = await _own_live_subscription(session, billing, user)
    if not subscription.cancel_at_period_end:
        return
    state = await subscription_state(session, billing, subscription)
    await deliver_for(
        session, billing, subscription, await billing.resume(state), grace_days=grace_days
    )


async def portal_url(session: AsyncSession, billing: BillingProvider, user: User) -> str | None:
    customer = await session.scalar(
        select(BillingCustomer.external_id).where(
            BillingCustomer.user_id == user.id, BillingCustomer.provider == billing.name
        )
    )
    return await billing.portal_url(customer) if customer else None


async def renew_fake(
    session: AsyncSession,
    billing: FakeBillingProvider,
    subscription_id: uuid.UUID,
    outcome: Literal["succeeds", "fails"],
    *,
    grace_days: int,
) -> Subscription:
    """Development: the subscription's next renewal, now (a scheduled downgrade applies, a
    scheduled cancellation ends it). Does not commit."""
    subscription = await session.get(Subscription, subscription_id)
    if subscription is None or subscription.provider is not BillingProviderName.fake:
        raise NotFoundError("Subscription not found.")
    if subscription.status is SubscriptionStatus.canceled:
        raise InvalidTransitionError("The subscription has ended.", {"reason": "canceled"})
    now = _now()
    state = await subscription_state(session, billing, subscription)
    if subscription.cancel_at_period_end:
        ended = SubscriptionState(**{**state.__dict__, "status": SubscriptionStatus.canceled.value})
        await deliver(
            session,
            billing,
            [billing.signed("subscription.canceled", billing.subscription_data(ended), now=now)],
            grace_days=grace_days,
        )
        await session.refresh(subscription)
        return subscription
    price_id = subscription.scheduled_plan_price_id or subscription.plan_price_id
    price = _required(await session.get(PlanPrice, price_id), "Price")
    external = external_price_id(price, billing.name) or ""
    if outcome == "fails":
        failed = SubscriptionState(**{**state.__dict__, "status": "past_due"})
        webhooks = [
            billing.signed("subscription.past_due", billing.subscription_data(failed), now=now),
            billing.signed(
                "transaction.payment_failed",
                billing.transaction_data(
                    transaction_id=f"txn_fake_{uuid.uuid4().hex[:20]}",
                    status="past_due",
                    customer_id=state.customer_external_id,
                    price_external_id=external,
                    amount_usd=price.amount_usd,
                    custom_data=state.custom_data,
                    subscription_id=subscription.external_id,
                    now=now,
                ),
                now=now,
            ),
        ]
    else:
        start = max(now, subscription.current_period_end)
        renewed = SubscriptionState(
            **{
                **state.__dict__,
                "status": "active",
                "price_external_id": external,
                "period_start": start,
                "period_end": next_period_end(start, price.interval),
            }
        )
        webhooks = [
            billing.signed("subscription.updated", billing.subscription_data(renewed), now=now),
            billing.signed(
                "transaction.completed",
                billing.transaction_data(
                    transaction_id=f"txn_fake_{uuid.uuid4().hex[:20]}",
                    status="completed",
                    customer_id=state.customer_external_id,
                    price_external_id=external,
                    amount_usd=price.amount_usd,
                    custom_data=state.custom_data,
                    subscription_id=subscription.external_id,
                    now=now,
                    period=(renewed.period_start, renewed.period_end),
                ),
                now=now,
            ),
        ]
    await deliver(session, billing, webhooks, grace_days=grace_days)
    await session.refresh(subscription)
    return subscription


# --- What customers see -----------------------------------------------------------------------


async def transactions_of(session: AsyncSession, user_id: uuid.UUID) -> list[BillingTransaction]:
    return list(
        await session.scalars(
            select(BillingTransaction)
            .where(BillingTransaction.user_id == user_id)
            .order_by(BillingTransaction.billed_at.desc())
            .limit(100)
        )
    )


_INVOICED = (
    TransactionStatus.completed,
    TransactionStatus.refunded,
    TransactionStatus.partially_refunded,
)


def invoice_path(transaction: BillingTransaction) -> str | None:
    """M52: where the studio opens a payment's invoice (relative to the API base): the
    stored URL, or for Paddle our route that asks Paddle for a fresh one."""
    if transaction.invoice_url:
        return transaction.invoice_url
    if transaction.provider is BillingProviderName.paddle and transaction.status in _INVOICED:
        return f"/billing/transactions/{transaction.id}/invoice"
    return None


async def invoice_url_of(
    session: AsyncSession, billing: BillingProvider, user: User, transaction_id: uuid.UUID
) -> str:
    """M52: a fresh invoice link of the user's own paid transaction (another user's, or one
    without an invoice, is not found)."""
    transaction = await session.get(BillingTransaction, transaction_id)
    if (
        transaction is None
        or transaction.user_id != user.id
        or transaction.status not in _INVOICED
        or transaction.provider is not billing.name
    ):
        raise NotFoundError("Invoice not found.")
    if transaction.invoice_url:
        return transaction.invoice_url
    url = await billing.invoice_url(transaction.external_id)
    if url is None:
        raise NotFoundError("Invoice not found.")
    return url


async def credit_history(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int = 100
) -> list[CreditEntry]:
    return list(
        await session.scalars(
            select(CreditEntry)
            .where(CreditEntry.user_id == user_id)
            .order_by(CreditEntry.created_at.desc())
            .limit(limit)
        )
    )
