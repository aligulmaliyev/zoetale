"""M43 A: the admin panel runs the business: revenue, the catalog, subscriptions,
transactions, credits, and coupons (`plans/milestones/M43/M43-decisions.md`).

Like `admin_service`, nothing here acts as a user: every query reads across users on
purpose. Every change is audited in its own transaction. A subscription or a refund changes
only through the billing provider's events (the fake provider answers them at once; Paddle
sends them as webhooks), so our tables never disagree with the provider.
"""

import csv
import io
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    BillingInterval,
    BillingProviderName,
    CreditEntryKind,
    EntitlementKey,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
    billing_mode,
)
from app.db.models.billing import (
    BillingEvent,
    BillingTransaction,
    Coupon,
    CreditEntry,
    CreditPack,
    Plan,
    PlanEntitlement,
    PlanPrice,
    Subscription,
)
from app.db.models.generation_cost import GenerationCost
from app.db.models.user import User
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.providers.billing import BillingProvider, FakeBillingProvider
from app.schemas.admin_business import (
    AdminCatalogRead,
    AdminCreditEntry,
    AdminCreditsRead,
    AdminPackRead,
    AdminPlanRead,
    AdminPriceRead,
    AdminSubscriptionDetail,
    AdminSubscriptionList,
    AdminSubscriptionRow,
    AdminTransactionList,
    AdminTransactionRow,
    BillingEventRead,
    BulkGrantResult,
    CatalogWarning,
    CouponCreate,
    CouponRead,
    CouponUpdate,
    CreditCheckResult,
    CreditDrift,
    MonthRevenue,
    PackCreate,
    PackReplace,
    PackUpdate,
    PlanCreate,
    PlanRevenue,
    PlanState,
    PlanUpdate,
    PriceCreate,
    RevenueRead,
    SubscriptionActionRequest,
)
from app.services import billing_service, coupons, credits
from app.services.admin_service import audit
from app.services.auth_service import normalize_email
from app.services.entitlements import FREE_PLAN_CODE, EntitlementValueError, parse_entitlement

PAGE = 50
_ZERO = Decimal(0)
_CENT = Decimal("0.01")
# A transaction's money: what it billed less what was refunded (failed ones billed nothing).
_PAID_STATUSES = (
    TransactionStatus.completed,
    TransactionStatus.partially_refunded,
    TransactionStatus.refunded,
)
_NET = BillingTransaction.amount_usd - BillingTransaction.refunded_usd
PACKS = "packs"


def _now() -> datetime:
    return datetime.now(UTC)


def _month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _months_back(moment: datetime, count: int) -> list[datetime]:
    """The first moments of the last `count` months, oldest first (this month last)."""
    starts = [_month_start(moment)]
    for _ in range(count - 1):
        previous = starts[-1] - timedelta(days=1)
        starts.append(_month_start(previous))
    return list(reversed(starts))


def monthly_amount(amount_usd: Decimal, interval: BillingInterval) -> Decimal:
    """Pure: a price per month (a yearly price spread over 12 months)."""
    return amount_usd if interval is BillingInterval.month else amount_usd / 12


def _gives_access(grace_days: int, now: datetime) -> Any:
    return or_(
        Subscription.status.in_((SubscriptionStatus.active, SubscriptionStatus.trialing)),
        and_(
            Subscription.status == SubscriptionStatus.past_due,
            Subscription.past_due_since > now - timedelta(days=grace_days),
        ),
    )


# --- Revenue ---------------------------------------------------------------------------------


async def revenue(session: AsyncSession, *, grace_days: int) -> RevenueRead:
    now = _now()
    month = _month_start(now)
    rows = (
        await session.execute(
            select(Subscription.user_id, Plan.code, PlanPrice.amount_usd, PlanPrice.interval)
            .join(PlanPrice, PlanPrice.id == Subscription.plan_price_id)
            .join(Plan, Plan.id == PlanPrice.plan_id)
            .where(_gives_access(grace_days, now))
        )
    ).all()
    mrr_by_plan: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    count_by_plan: dict[str, int] = defaultdict(int)
    for _, code, amount, interval in rows:
        mrr_by_plan[code] += monthly_amount(amount, interval)
        count_by_plan[code] += 1
    mrr = sum(mrr_by_plan.values(), _ZERO)
    paying = len({user_id for user_id, *_ in rows})

    async def count(*conditions: Any) -> int:
        return int(
            await session.scalar(select(func.count(Subscription.id)).where(*conditions)) or 0
        )

    # Revenue this month by plan (subscription payments) and packs.
    revenue_rows = (
        await session.execute(
            select(Plan.code, func.coalesce(func.sum(_NET), 0))
            .select_from(BillingTransaction)
            .outerjoin(PlanPrice, PlanPrice.id == BillingTransaction.plan_price_id)
            .outerjoin(Plan, Plan.id == PlanPrice.plan_id)
            .where(
                BillingTransaction.status.in_(_PAID_STATUSES),
                BillingTransaction.billed_at >= month,
            )
            .group_by(Plan.code)
        )
    ).all()
    revenue_by_plan = {code or PACKS: Decimal(total) for code, total in revenue_rows}
    plan_of_owner = func.coalesce(
        select(Plan.code).where(Plan.id == User.plan_id).correlate(User).scalar_subquery(),
        FREE_PLAN_CODE,
    )
    cost_rows = (
        await session.execute(
            select(plan_of_owner, func.coalesce(func.sum(GenerationCost.cost_usd), 0))
            .select_from(GenerationCost)
            .join(User, User.id == GenerationCost.owner_id)
            .where(GenerationCost.created_at >= month)
            .group_by(plan_of_owner)
        )
    ).all()
    cost_by_plan = {code: Decimal(total) for code, total in cost_rows}
    codes = sorted({*mrr_by_plan, *revenue_by_plan, *cost_by_plan} - {PACKS})
    by_plan = [
        PlanRevenue(
            plan_code=code,
            active_subscriptions=count_by_plan.get(code, 0),
            mrr_usd=mrr_by_plan.get(code, _ZERO).quantize(_CENT),
            revenue_month_usd=revenue_by_plan.get(code, _ZERO).quantize(_CENT),
            cost_month_usd=cost_by_plan.get(code, _ZERO).quantize(_CENT),
            margin_month_usd=(
                revenue_by_plan.get(code, _ZERO) - cost_by_plan.get(code, _ZERO)
            ).quantize(_CENT),
        )
        for code in codes
    ]
    refunds = await session.scalar(
        select(func.coalesce(func.sum(BillingTransaction.refunded_usd), 0)).where(
            BillingTransaction.refunded_usd > 0, BillingTransaction.updated_at >= month
        )
    )
    starts = _months_back(now, 12)
    months: list[MonthRevenue] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else now + timedelta(seconds=1)
        month_revenue = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(_NET), 0)).where(
                    BillingTransaction.status.in_(_PAID_STATUSES),
                    BillingTransaction.billed_at >= start,
                    BillingTransaction.billed_at < end,
                )
            )
            or 0
        )
        month_cost = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
                    GenerationCost.created_at >= start, GenerationCost.created_at < end
                )
            )
            or 0
        )
        months.append(
            MonthRevenue(
                month=start.strftime("%Y-%m"),
                revenue_usd=month_revenue.quantize(_CENT),
                cost_usd=month_cost.quantize(_CENT),
                margin_usd=(month_revenue - month_cost).quantize(_CENT),
            )
        )
    this_month = months[-1]
    return RevenueRead(
        mrr_usd=mrr.quantize(_CENT),
        arr_usd=(mrr * 12).quantize(_CENT),
        active_subscriptions=len(rows),
        paying_users=paying,
        arpu_usd=(mrr / paying).quantize(_CENT) if paying else _ZERO,
        new_this_month=await count(Subscription.created_at >= month),
        churned_this_month=await count(Subscription.canceled_at >= month),
        trialing=await count(Subscription.status == SubscriptionStatus.trialing),
        past_due=await count(Subscription.status == SubscriptionStatus.past_due),
        pack_revenue_month_usd=revenue_by_plan.get(PACKS, _ZERO).quantize(_CENT),
        refunds_month_usd=Decimal(refunds or 0).quantize(_CENT),
        revenue_month_usd=this_month.revenue_usd,
        cost_month_usd=this_month.cost_usd,
        margin_month_usd=this_month.margin_usd,
        by_plan=by_plan,
        months=months,
    )


# --- Catalog ---------------------------------------------------------------------------------


def plan_state(plan: Plan) -> PlanState:
    if plan.archived_at is not None:
        return "archived"
    if plan.is_draft:
        return "draft"
    return "public" if plan.is_public else "hidden"


def catalog_warnings(
    plans: Sequence[Plan], packs: Sequence[CreditPack], provider: BillingProviderName
) -> list[CatalogWarning]:
    """Pure: what would stop a customer from buying something that is offered."""
    warnings: list[CatalogWarning] = []
    for plan in plans:
        state = plan_state(plan)
        if state in ("draft", "archived") or plan.code == FREE_PLAN_CODE:
            continue
        active = [price for price in plan.prices if price.is_active]
        if state == "public" and not active:
            warnings.append(
                CatalogWarning(
                    code="no_active_price",
                    target_type="plan",
                    target_id=plan.id,
                    message=f"{plan.code} is public but has no active price.",
                )
            )
        for price in active:
            if not price.provider_price_ids.get(provider.value):
                warnings.append(
                    CatalogWarning(
                        code="missing_price_id",
                        target_type="price",
                        target_id=price.id,
                        message=(
                            f"{plan.code} ({price.interval.value}) has no {provider.value} "
                            "price id."
                        ),
                    )
                )
    for pack in packs:
        if pack.is_active and not pack.provider_price_ids.get(provider.value):
            warnings.append(
                CatalogWarning(
                    code="missing_price_id",
                    target_type="pack",
                    target_id=pack.id,
                    message=f"Pack {pack.code} has no {provider.value} price id.",
                )
            )
    return warnings


async def _subscription_counts(session: AsyncSession) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(Subscription.plan_price_id, func.count())
        .where(Subscription.status != SubscriptionStatus.canceled)
        .group_by(Subscription.plan_price_id)
    )
    return {price_id: count for price_id, count in rows.all()}


def _pack_read(pack: CreditPack) -> AdminPackRead:
    return AdminPackRead(
        id=pack.id,
        code=pack.code,
        name=pack.name,
        credits=pack.credits,
        amount_usd=pack.amount_usd,
        provider_price_ids=pack.provider_price_ids,
        is_active=pack.is_active,
        sort=pack.sort,
    )


async def catalog(
    session: AsyncSession,
    provider: BillingProviderName | None,
    *,
    credit_cost_usd: Decimal,
    credits_per_video_minute: int,
) -> AdminCatalogRead:
    """The catalog editor's view. While billing is off (M48: `provider` None) the price ids
    are checked against Paddle, the provider they will be sold through."""
    plans = list(
        await session.scalars(
            select(Plan).order_by(Plan.sort, Plan.code).execution_options(populate_existing=True)
        )
    )
    packs = list(
        await session.scalars(
            select(CreditPack)
            .order_by(CreditPack.sort, CreditPack.code)
            .execution_options(populate_existing=True)
        )
    )
    counts = await _subscription_counts(session)
    return AdminCatalogRead(
        provider=billing_mode(provider),
        plans=[
            AdminPlanRead(
                id=plan.id,
                code=plan.code,
                name=plan.name,
                description=plan.description,
                sort=plan.sort,
                state=plan_state(plan),
                prices=[
                    AdminPriceRead(
                        id=price.id,
                        interval=price.interval,
                        amount_usd=price.amount_usd,
                        provider_price_ids=price.provider_price_ids,
                        is_active=price.is_active,
                        subscription_count=counts.get(price.id, 0),
                    )
                    for price in sorted(
                        plan.prices, key=lambda item: (not item.is_active, item.interval.value)
                    )
                ],
                entitlements={item.key.value: item.value for item in plan.entitlements},
                subscription_count=sum(counts.get(price.id, 0) for price in plan.prices),
            )
            for plan in plans
        ],
        packs=[_pack_read(pack) for pack in packs],
        warnings=catalog_warnings(plans, packs, provider or BillingProviderName.paddle),
        credit_cost_usd=credit_cost_usd,
        credits_per_video_minute=credits_per_video_minute,
    )


async def _plan(session: AsyncSession, plan_id: uuid.UUID) -> Plan:
    plan = await session.get(Plan, plan_id, populate_existing=True, with_for_update=True)
    if plan is None:
        raise NotFoundError("Plan not found.")
    return plan


def _plan_snapshot(plan: Plan) -> dict[str, Any]:
    return {
        "name": plan.name,
        "description": plan.description,
        "sort": plan.sort,
        "state": plan_state(plan),
        "entitlements": {item.key.value: item.value for item in plan.entitlements},
    }


async def create_plan(session: AsyncSession, body: PlanCreate, actor: User) -> uuid.UUID:
    if await session.scalar(select(Plan.id).where(Plan.code == body.code)) is not None:
        raise InvalidInputError("A plan with this code exists.", {"reason": "code_taken"})
    plan = Plan(
        code=body.code,
        name=body.name.model_dump(),
        description=body.description.model_dump(),
        sort=body.sort,
        is_public=True,
        is_draft=True,
    )
    session.add(plan)
    await session.flush()
    audit(
        session,
        actor,
        "plan.created",
        target_type="plan",
        target_id=plan.id,
        after={"code": plan.code},
    )
    await session.commit()
    return plan.id


def checked_entitlements(values: dict[str, Any]) -> dict[EntitlementKey, Any]:
    """Pure: every given key checked (422 for an unknown key or a wrong value)."""
    checked: dict[EntitlementKey, Any] = {}
    for name, value in values.items():
        try:
            key = EntitlementKey(name)
        except ValueError:
            raise InvalidInputError(f"Unknown entitlement {name}.") from None
        if value is None:
            continue
        try:
            checked[key] = parse_entitlement(key, value)
        except EntitlementValueError as error:
            raise InvalidInputError(str(error)) from None
    return checked


async def update_plan(
    session: AsyncSession, plan_id: uuid.UUID, body: PlanUpdate, actor: User
) -> None:
    plan = await _plan(session, plan_id)
    before = _plan_snapshot(plan)
    if body.name is not None:
        plan.name = body.name.model_dump()
    if body.description is not None:
        plan.description = body.description.model_dump()
    if body.sort is not None:
        plan.sort = body.sort
    if body.state is not None:
        if body.state == "archived" and plan.code == FREE_PLAN_CODE:
            raise InvalidTransitionError("The Free plan cannot be archived.", {"reason": "free"})
        plan.is_draft = body.state == "draft"
        plan.is_public = body.state in ("draft", "public")
        plan.archived_at = (plan.archived_at or _now()) if body.state == "archived" else None
    if body.entitlements is not None:
        values = checked_entitlements(body.entitlements)
        # The old rows go first: the unit of work would insert the new ones before deleting
        # the replaced ones, and a key kept across the save would break (plan_id, key).
        plan.entitlements.clear()
        await session.flush()
        plan.entitlements = [
            PlanEntitlement(plan_id=plan.id, key=key, value=value) for key, value in values.items()
        ]
        await session.flush()
    audit(
        session,
        actor,
        "plan.updated",
        target_type="plan",
        target_id=plan.id,
        before=before,
        after=_plan_snapshot(plan),
    )
    await session.commit()


async def add_price(
    session: AsyncSession, plan_id: uuid.UUID, body: PriceCreate, actor: User
) -> None:
    """A new price row. The plan's active price of the same interval is retired: its
    subscriptions keep it, new checkouts use the new one."""
    plan = await _plan(session, plan_id)
    if plan.code == FREE_PLAN_CODE:
        raise InvalidTransitionError("The Free plan has no prices.", {"reason": "free"})
    retired = []
    for price in plan.prices:
        if price.is_active and price.interval is body.interval:
            price.is_active = False
            retired.append(str(price.id))
    price = PlanPrice(
        plan_id=plan.id,
        interval=body.interval,
        amount_usd=body.amount_usd,
        provider_price_ids=body.provider_price_ids.as_dict(),
        is_active=True,
    )
    session.add(price)
    await session.flush()
    audit(
        session,
        actor,
        "price.created",
        target_type="plan",
        target_id=plan.id,
        before={"retired": retired},
        after={
            "price_id": str(price.id),
            "interval": body.interval.value,
            "amount_usd": str(body.amount_usd),
        },
    )
    await session.commit()


async def set_price_ids(
    session: AsyncSession, price_id: uuid.UUID, ids: dict[str, str], actor: User
) -> None:
    price = await session.get(PlanPrice, price_id, with_for_update=True)
    if price is None:
        raise NotFoundError("Price not found.")
    before = dict(price.provider_price_ids)
    price.provider_price_ids = ids
    audit(
        session,
        actor,
        "price.provider_ids",
        target_type="price",
        target_id=price.id,
        before=before,
        after=ids,
    )
    await session.commit()


async def create_pack(session: AsyncSession, body: PackCreate, actor: User) -> None:
    if await session.scalar(select(CreditPack.id).where(CreditPack.code == body.code)):
        raise InvalidInputError("A pack with this code exists.", {"reason": "code_taken"})
    pack = CreditPack(
        code=body.code,
        name=body.name.model_dump(),
        credits=body.credits,
        amount_usd=body.amount_usd,
        provider_price_ids=body.provider_price_ids.as_dict(),
        sort=body.sort,
        is_active=True,
    )
    session.add(pack)
    await session.flush()
    audit(
        session,
        actor,
        "pack.created",
        target_type="pack",
        target_id=pack.id,
        after=_pack_read(pack).model_dump(mode="json"),
    )
    await session.commit()


async def _pack(session: AsyncSession, pack_id: uuid.UUID) -> CreditPack:
    pack = await session.get(CreditPack, pack_id, with_for_update=True, populate_existing=True)
    if pack is None:
        raise NotFoundError("Pack not found.")
    return pack


async def update_pack(
    session: AsyncSession, pack_id: uuid.UUID, body: PackUpdate, actor: User
) -> None:
    pack = await _pack(session, pack_id)
    before = _pack_read(pack).model_dump(mode="json")
    if body.name is not None:
        pack.name = body.name.model_dump()
    if body.sort is not None:
        pack.sort = body.sort
    if body.is_active is not None:
        pack.is_active = body.is_active
    if body.provider_price_ids is not None:
        pack.provider_price_ids = body.provider_price_ids.as_dict()
    audit(
        session,
        actor,
        "pack.updated",
        target_type="pack",
        target_id=pack.id,
        before=before,
        after=_pack_read(pack).model_dump(mode="json"),
    )
    await session.commit()


async def replace_pack(
    session: AsyncSession, pack_id: uuid.UUID, body: PackReplace, actor: User
) -> None:
    """A new amount or credit count is a new pack; the old one stops being sold (its
    transactions keep pointing at it)."""
    pack = await _pack(session, pack_id)
    base = pack.code.split("-v")[0]
    existing = set(
        await session.scalars(select(CreditPack.code).where(CreditPack.code.like(f"{base}%")))
    )
    number = 2
    while f"{base}-v{number}" in existing:
        number += 1
    pack.is_active = False
    new = CreditPack(
        code=f"{base}-v{number}",
        name=pack.name,
        credits=body.credits,
        amount_usd=body.amount_usd,
        provider_price_ids=body.provider_price_ids.as_dict(),
        sort=pack.sort,
        is_active=True,
    )
    session.add(new)
    await session.flush()
    audit(
        session,
        actor,
        "pack.replaced",
        target_type="pack",
        target_id=pack.id,
        before=_pack_read(pack).model_dump(mode="json"),
        after=_pack_read(new).model_dump(mode="json"),
    )
    await session.commit()


# --- Subscriptions ---------------------------------------------------------------------------


async def _subscription_rows(
    session: AsyncSession, subscriptions: Sequence[Subscription]
) -> list[AdminSubscriptionRow]:
    if not subscriptions:
        return []
    emails = dict(
        (
            await session.execute(
                select(User.id, User.email).where(
                    User.id.in_({item.user_id for item in subscriptions})
                )
            )
        ).all()
    )
    scheduled_ids = {item.scheduled_plan_price_id for item in subscriptions} - {None}
    scheduled = (
        dict(
            (
                await session.execute(
                    select(PlanPrice.id, Plan.code)
                    .join(Plan, Plan.id == PlanPrice.plan_id)
                    .where(PlanPrice.id.in_(scheduled_ids))
                )
            ).all()
        )
        if scheduled_ids
        else {}
    )
    return [
        AdminSubscriptionRow(
            id=item.id,
            user_id=item.user_id,
            email=emails.get(item.user_id) if item.user_id is not None else None,
            provider=item.provider,
            external_id=item.external_id,
            plan_code=item.plan_price.plan.code,
            interval=item.plan_price.interval,
            amount_usd=item.plan_price.amount_usd,
            status=item.status,
            current_period_start=item.current_period_start,
            current_period_end=item.current_period_end,
            cancel_at_period_end=item.cancel_at_period_end,
            scheduled_plan_code=scheduled.get(item.scheduled_plan_price_id)
            if item.scheduled_plan_price_id
            else None,
            created_at=item.created_at,
        )
        for item in subscriptions
    ]


async def list_subscriptions(
    session: AsyncSession,
    *,
    plan_code: str | None,
    status: SubscriptionStatus | None,
    provider: BillingProviderName | None,
    offset: int,
) -> AdminSubscriptionList:
    statement = select(Subscription)
    if plan_code:
        statement = (
            statement.join(PlanPrice, PlanPrice.id == Subscription.plan_price_id)
            .join(Plan, Plan.id == PlanPrice.plan_id)
            .where(Plan.code == plan_code)
        )
    if status is not None:
        statement = statement.where(Subscription.status == status)
    if provider is not None:
        statement = statement.where(Subscription.provider == provider)
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    items = list(
        await session.scalars(
            statement.order_by(Subscription.created_at.desc(), Subscription.id)
            .offset(offset)
            .limit(PAGE)
            .execution_options(populate_existing=True)
        )
    )
    return AdminSubscriptionList(
        subscriptions=await _subscription_rows(session, items),
        total=total,
        offset=offset,
        limit=PAGE,
    )


async def _transaction_rows(
    session: AsyncSession, transactions: Sequence[BillingTransaction]
) -> list[AdminTransactionRow]:
    if not transactions:
        return []
    emails = dict(
        (
            await session.execute(
                select(User.id, User.email).where(
                    User.id.in_({item.user_id for item in transactions})
                )
            )
        ).all()
    )
    price_ids = {item.plan_price_id for item in transactions} - {None}
    pack_ids = {item.credit_pack_id for item in transactions} - {None}
    plan_codes = (
        dict(
            (
                await session.execute(
                    select(PlanPrice.id, Plan.code)
                    .join(Plan, Plan.id == PlanPrice.plan_id)
                    .where(PlanPrice.id.in_(price_ids))
                )
            ).all()
        )
        if price_ids
        else {}
    )
    pack_codes = (
        dict(
            (
                await session.execute(
                    select(CreditPack.id, CreditPack.code).where(CreditPack.id.in_(pack_ids))
                )
            ).all()
        )
        if pack_ids
        else {}
    )
    return [
        AdminTransactionRow(
            id=item.id,
            user_id=item.user_id,
            email=emails.get(item.user_id) if item.user_id is not None else None,
            provider=item.provider,
            external_id=item.external_id,
            kind=item.kind,
            status=item.status,
            amount_usd=item.amount_usd,
            refunded_usd=item.refunded_usd,
            refund_requested_at=item.refund_requested_at,
            credits=item.credits,
            item_code=(
                plan_codes.get(item.plan_price_id)
                if item.plan_price_id
                else pack_codes.get(item.credit_pack_id)
                if item.credit_pack_id
                else None
            ),
            invoice_url=item.invoice_url,
            billed_at=item.billed_at,
        )
        for item in transactions
    ]


async def _subscription(session: AsyncSession, subscription_id: uuid.UUID) -> Subscription:
    # The plan price is joined eagerly; only the subscription row is locked.
    subscription = await session.scalar(
        select(Subscription)
        .where(Subscription.id == subscription_id)
        .with_for_update(of=Subscription)
        .execution_options(populate_existing=True)
    )
    if subscription is None:
        raise NotFoundError("Subscription not found.")
    return subscription


async def subscription_detail(
    session: AsyncSession, subscription_id: uuid.UUID, billing: BillingProvider
) -> AdminSubscriptionDetail:
    subscription = await session.get(Subscription, subscription_id, populate_existing=True)
    if subscription is None:
        raise NotFoundError("Subscription not found.")
    (row,) = await _subscription_rows(session, [subscription])
    data = BillingEvent.payload["data"]
    events = await session.scalars(
        select(BillingEvent)
        .where(
            BillingEvent.provider == subscription.provider,
            or_(
                data["id"].astext == subscription.external_id,
                data["subscription_id"].astext == subscription.external_id,
            ),
        )
        .order_by(BillingEvent.created_at.desc())
        .limit(100)
    )
    transactions = await session.scalars(
        select(BillingTransaction)
        .where(BillingTransaction.subscription_id == subscription.id)
        .order_by(BillingTransaction.billed_at.desc())
        .limit(100)
    )
    return AdminSubscriptionDetail(
        **row.model_dump(),
        events=[
            BillingEventRead(
                id=event.id,
                event_id=event.event_id,
                event_type=event.event_type,
                created_at=event.created_at,
                processed_at=event.processed_at,
                error_message=event.error_message,
            )
            for event in events
        ],
        transactions=await _transaction_rows(session, list(transactions)),
        can_renew=isinstance(billing, FakeBillingProvider)
        and subscription.provider is BillingProviderName.fake
        and subscription.status is not SubscriptionStatus.canceled,
    )


def _check_action(subscription: Subscription, body: SubscriptionActionRequest) -> None:
    """Pure: 409 for an action the subscription's state does not allow."""
    status = subscription.status
    if status is SubscriptionStatus.canceled:
        raise InvalidTransitionError("The subscription has ended.", {"reason": "canceled"})
    allowed = {
        "change_plan": status in (SubscriptionStatus.active, SubscriptionStatus.trialing),
        "cancel_at_period_end": not subscription.cancel_at_period_end
        and status is not SubscriptionStatus.paused,
        "cancel_now": True,
        "resume": subscription.cancel_at_period_end,
        "pause": status in (SubscriptionStatus.active, SubscriptionStatus.past_due),
        "unpause": status is SubscriptionStatus.paused,
        "extend": status in (SubscriptionStatus.active, SubscriptionStatus.trialing),
    }
    if not allowed[body.action]:
        raise InvalidTransitionError(
            "This subscription cannot do that now.", {"reason": "not_allowed", "status": status}
        )


async def act_on_subscription(
    session: AsyncSession,
    subscription_id: uuid.UUID,
    body: SubscriptionActionRequest,
    billing: BillingProvider,
    actor: User,
    *,
    grace_days: int,
) -> None:
    """Change, cancel, resume, pause, unpause, or extend through the provider; the events it
    answers (or sends) change our copy. Audited; commits."""
    # M52: the provider's lock before the row lock, the order every webhook takes them in.
    await billing_service.lock_billing(session, billing.name)
    subscription = await _subscription(session, subscription_id)
    if subscription.provider is not billing.name:
        raise InvalidTransitionError(
            "This subscription belongs to another billing provider.", {"reason": "provider"}
        )
    _check_action(subscription, body)
    before = {
        "status": subscription.status.value,
        "plan_price_id": str(subscription.plan_price_id),
        "current_period_end": subscription.current_period_end.isoformat(),
        "cancel_at_period_end": subscription.cancel_at_period_end,
    }
    state = await billing_service.subscription_state(session, billing, subscription)
    after: dict[str, Any] = {}
    match body.action:
        case "change_plan":
            price = await session.get(PlanPrice, body.plan_price_id)
            if price is None or not price.is_active:
                raise NotFoundError("Price not found.")
            after["applies"] = await billing_service.change_subscription_plan(
                session, billing, subscription, price, grace_days=grace_days
            )
            after["plan_price_id"] = str(price.id)
            await session.flush()
            audit_action = "subscription.plan_changed"
        case "cancel_at_period_end":
            webhooks = await billing.cancel(state)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            audit_action = "subscription.cancel_scheduled"
        case "cancel_now":
            webhooks = await billing.cancel_now(state)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            audit_action = "subscription.canceled"
        case "resume":
            webhooks = await billing.resume(state)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            audit_action = "subscription.resumed"
        case "pause":
            webhooks = await billing.pause(state)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            audit_action = "subscription.paused"
        case "unpause":
            webhooks = await billing.resume_paused(state)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            audit_action = "subscription.unpaused"
        case "extend":
            days = body.days or 0
            new_end = subscription.current_period_end + timedelta(days=days)
            webhooks = await billing.extend(state, new_end)
            await billing_service.deliver_for(
                session, billing, subscription, webhooks, grace_days=grace_days
            )
            after["days"] = days
            after["requested_period_end"] = new_end.isoformat()
            audit_action = "subscription.extended"
    audit(
        session,
        actor,
        audit_action,
        target_type="subscription",
        target_id=subscription.id,
        before=before,
        after=after,
    )
    await session.commit()


# --- Transactions ----------------------------------------------------------------------------


def _transactions_statement(
    *,
    kind: TransactionKind | None,
    status: TransactionStatus | None,
    provider: BillingProviderName | None,
    email: str,
    since: datetime | None,
    until: datetime | None,
) -> Select[BillingTransaction]:
    statement = select(BillingTransaction)
    if kind is not None:
        statement = statement.where(BillingTransaction.kind == kind)
    if status is not None:
        statement = statement.where(BillingTransaction.status == status)
    if provider is not None:
        statement = statement.where(BillingTransaction.provider == provider)
    if email.strip():
        statement = statement.join(User, User.id == BillingTransaction.user_id).where(
            func.lower(User.email).like(f"%{email.strip().lower()}%")
        )
    if since is not None:
        statement = statement.where(BillingTransaction.billed_at >= since)
    if until is not None:
        statement = statement.where(BillingTransaction.billed_at < until)
    return statement


async def list_transactions(
    session: AsyncSession,
    *,
    kind: TransactionKind | None,
    status: TransactionStatus | None,
    provider: BillingProviderName | None,
    email: str,
    since: datetime | None,
    until: datetime | None,
    offset: int,
) -> AdminTransactionList:
    statement = _transactions_statement(
        kind=kind, status=status, provider=provider, email=email, since=since, until=until
    )
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    items = list(
        await session.scalars(
            statement.order_by(BillingTransaction.billed_at.desc(), BillingTransaction.id)
            .offset(offset)
            .limit(PAGE)
            .execution_options(populate_existing=True)
        )
    )
    return AdminTransactionList(
        transactions=await _transaction_rows(session, items),
        total=total,
        offset=offset,
        limit=PAGE,
    )


def csv_cell(value: object) -> str:
    """Spreadsheet-safe: a cell starting with = + - @ is not a formula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(header: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    for row in rows:
        writer.writerow(csv_cell(value) for value in row)
    return buffer.getvalue()


async def transactions_csv(session: AsyncSession, **filters: Any) -> str:
    statement = _transactions_statement(**filters)
    items = list(
        await session.scalars(
            statement.order_by(BillingTransaction.billed_at.desc()).limit(100_000)
        )
    )
    rows = await _transaction_rows(session, items)
    return to_csv(
        (
            "billed_at",
            "email",
            "provider",
            "external_id",
            "kind",
            "item",
            "status",
            "amount_usd",
            "refunded_usd",
            "credits",
        ),
        [
            (
                row.billed_at.isoformat(),
                row.email,
                row.provider.value,
                row.external_id,
                row.kind.value,
                row.item_code,
                row.status.value,
                row.amount_usd,
                row.refunded_usd,
                row.credits,
            )
            for row in rows
        ],
    )


async def refund(
    session: AsyncSession,
    transaction_id: uuid.UUID,
    amount_usd: Decimal | None,
    billing: BillingProvider,
    actor: User,
    *,
    grace_days: int,
) -> None:
    """A full or partial refund through the provider; its event marks the transaction (the
    fake provider's at once, Paddle's when Paddle approves it). Audited; commits."""
    await billing_service.lock_billing(session, billing.name)
    transaction = await session.get(
        BillingTransaction, transaction_id, with_for_update=True, populate_existing=True
    )
    if transaction is None:
        raise NotFoundError("Transaction not found.")
    if transaction.provider is not billing.name:
        raise InvalidTransitionError(
            "This payment belongs to another billing provider.", {"reason": "provider"}
        )
    if transaction.status not in (
        TransactionStatus.completed,
        TransactionStatus.partially_refunded,
    ):
        raise InvalidTransitionError("This payment cannot be refunded.", {"reason": "status"})
    if transaction.refund_requested_at is not None:
        raise InvalidTransitionError(
            "A refund of this payment is waiting for the provider.", {"reason": "pending"}
        )
    remaining = transaction.amount_usd - transaction.refunded_usd
    if amount_usd is not None and amount_usd > remaining:
        raise InvalidInputError(
            "The refund is more than what is left to refund.",
            {"remaining_usd": str(remaining)},
        )
    is_full = amount_usd is None or (amount_usd == remaining and transaction.refunded_usd == 0)
    transaction.refund_requested_at = _now()
    await session.flush()
    webhooks = await billing.refund(
        transaction.external_id, amount_usd=None if is_full else amount_usd
    )
    await billing_service.deliver(session, billing, webhooks, grace_days=grace_days)
    audit(
        session,
        actor,
        "transaction.refund_requested",
        target_type="transaction",
        target_id=transaction.id,
        before={"refunded_usd": str(transaction.amount_usd - remaining)},
        after={"amount_usd": str(amount_usd if amount_usd is not None else remaining)},
    )
    await session.commit()


# --- Credits ---------------------------------------------------------------------------------


async def _user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id, populate_existing=True)
    if user is None:
        raise NotFoundError("User not found.", {"user_id": str(user_id)})
    return user


async def user_credits(session: AsyncSession, user_id: uuid.UUID) -> AdminCreditsRead:
    user = await _user(session, user_id)
    balance = await credits.balance(session, user.id, credits.current_pricing())
    actor = User.__table__.alias("actor")
    rows = await session.execute(
        select(CreditEntry, actor.c.email)
        .outerjoin(actor, actor.c.id == CreditEntry.actor_id)
        .where(CreditEntry.user_id == user.id)
        .order_by(CreditEntry.created_at.desc(), CreditEntry.id)
        .limit(200)
    )
    return AdminCreditsRead(
        monthly=balance.monthly,
        lasting=balance.lasting,
        held=balance.held,
        available=balance.available,
        is_unlimited=credits.is_unlimited(user),
        entries=[
            AdminCreditEntry(
                id=entry.id,
                kind=entry.kind,
                bucket=entry.bucket,
                delta=entry.delta,
                note=entry.note,
                job_id=entry.job_id,
                transaction_id=entry.transaction_id,
                actor_email=email,
                created_at=entry.created_at,
            )
            for entry, email in rows.all()
        ],
    )


async def grant_credits(
    session: AsyncSession, user_id: uuid.UUID, amount: int, reason: str, actor: User
) -> None:
    user = await _user(session, user_id)
    await credits.grant(
        session,
        user.id,
        amount,
        kind=CreditEntryKind.admin_grant,
        actor_id=actor.id,
        note=reason.strip(),
    )
    audit(
        session,
        actor,
        "credits.granted",
        target_type="user",
        target_id=user.id,
        after={"credits": amount, "reason": reason.strip()},
    )
    await session.commit()


async def deduct_credits(
    session: AsyncSession, user_id: uuid.UUID, amount: int, reason: str, actor: User
) -> None:
    """409 when the user has fewer credits than that (a deduction never goes below zero)."""
    user = await _user(session, user_id)
    await credits.lock_credits(session, user.id)
    await session.refresh(user)
    if user.credits_monthly + user.credits_lasting < amount:
        raise InvalidTransitionError(
            "The user has fewer credits than that.",
            {"reason": "not_enough", "credits": user.credits_monthly + user.credits_lasting},
        )
    await credits.deduct(
        session,
        user.id,
        amount,
        kind=CreditEntryKind.admin_deduct,
        actor_id=actor.id,
        note=reason.strip(),
    )
    audit(
        session,
        actor,
        "credits.deducted",
        target_type="user",
        target_id=user.id,
        after={"credits": amount, "reason": reason.strip()},
    )
    await session.commit()


async def bulk_grant(
    session: AsyncSession, emails: Sequence[str], amount: int, reason: str, actor: User
) -> BulkGrantResult:
    wanted = list(dict.fromkeys(normalize_email(email) for email in emails if email.strip()))
    found = dict(
        (await session.execute(select(User.email, User.id).where(User.email.in_(wanted)))).all()
    )
    for email in wanted:
        if email in found:
            await credits.grant(
                session,
                found[email],
                amount,
                kind=CreditEntryKind.admin_grant,
                actor_id=actor.id,
                note=reason.strip(),
            )
    skipped = [email for email in wanted if email not in found]
    audit(
        session,
        actor,
        "credits.bulk_granted",
        target_type="users",
        target_id=len(found),
        after={
            "credits": amount,
            "reason": reason.strip(),
            "users": len(found),
            "skipped": skipped,
        },
    )
    await session.commit()
    return BulkGrantResult(granted=len(found), skipped=skipped)


async def check_ledger(session: AsyncSession) -> CreditCheckResult:
    """Every user's cached balances against their ledger; changes nothing."""
    rows = await session.execute(
        select(CreditEntry.user_id, CreditEntry.bucket, func.sum(CreditEntry.delta))
        .where(CreditEntry.user_id.is_not(None))
        .group_by(CreditEntry.user_id, CreditEntry.bucket)
    )
    sums: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)
    for user_id, bucket, total in rows.all():
        if user_id is not None:
            sums[user_id][bucket.value] = int(total)
    users = (
        await session.execute(
            select(User.id, User.email, User.credits_monthly, User.credits_lasting)
        )
    ).all()
    drift = []
    for user_id, email, monthly, lasting in users:
        ledger = sums.get(user_id, {})
        if ledger.get("monthly", 0) != monthly or ledger.get("lasting", 0) != lasting:
            drift.append(
                CreditDrift(
                    user_id=user_id,
                    email=email,
                    cached_monthly=monthly,
                    ledger_monthly=ledger.get("monthly", 0),
                    cached_lasting=lasting,
                    ledger_lasting=ledger.get("lasting", 0),
                )
            )
    return CreditCheckResult(checked=len(users), drift=drift)


async def credits_csv(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
) -> str:
    statement = select(CreditEntry, User.email).join(User, User.id == CreditEntry.user_id)
    if user_id is not None:
        statement = statement.where(CreditEntry.user_id == user_id)
    if since is not None:
        statement = statement.where(CreditEntry.created_at >= since)
    if until is not None:
        statement = statement.where(CreditEntry.created_at < until)
    rows = (await session.execute(statement.order_by(CreditEntry.created_at).limit(200_000))).all()
    return to_csv(
        ("created_at", "email", "kind", "bucket", "delta", "note", "job_id", "transaction_id"),
        [
            (
                entry.created_at.isoformat(),
                email,
                entry.kind.value,
                entry.bucket.value,
                entry.delta,
                entry.note,
                entry.job_id,
                entry.transaction_id,
            )
            for entry, email in rows
        ],
    )


# --- Coupons ---------------------------------------------------------------------------------


def _coupon_read(coupon: Coupon) -> CouponRead:
    return CouponRead(
        id=coupon.id,
        code=coupon.code,
        percent_off=coupon.percent_off,
        amount_off_usd=coupon.amount_off_usd,
        plan_codes=coupon.plan_codes,
        intervals=[BillingInterval(value) for value in coupon.intervals],
        applies_to_packs=coupon.applies_to_packs,
        max_uses=coupon.max_uses,
        uses=coupon.uses,
        expires_at=coupon.expires_at,
        is_active=coupon.is_active,
        provider_discount_ids=coupon.provider_discount_ids,
        note=coupon.note,
        created_at=coupon.created_at,
    )


async def list_coupons(session: AsyncSession) -> list[CouponRead]:
    rows = await session.scalars(
        select(Coupon).order_by(Coupon.created_at.desc()).execution_options(populate_existing=True)
    )
    return [_coupon_read(coupon) for coupon in rows]


async def create_coupon(session: AsyncSession, body: CouponCreate, actor: User) -> CouponRead:
    code = coupons.normalize_code(body.code)
    if await session.scalar(select(Coupon.id).where(Coupon.code == code)) is not None:
        raise InvalidInputError("A coupon with this code exists.", {"reason": "code_taken"})
    coupon = Coupon(
        code=code,
        percent_off=body.percent_off,
        amount_off_usd=body.amount_off_usd,
        plan_codes=body.plan_codes,
        intervals=sorted({interval.value for interval in body.intervals}),
        applies_to_packs=body.applies_to_packs,
        max_uses=body.max_uses,
        expires_at=body.expires_at,
        is_active=True,
        provider_discount_ids=(
            {"paddle": body.paddle_discount_id.strip()} if body.paddle_discount_id.strip() else {}
        ),
        note=body.note,
        uses=0,
    )
    session.add(coupon)
    await session.flush()
    await session.refresh(coupon)
    read = _coupon_read(coupon)
    audit(
        session,
        actor,
        "coupon.created",
        target_type="coupon",
        target_id=coupon.id,
        after=read.model_dump(mode="json"),
    )
    await session.commit()
    return read


async def update_coupon(
    session: AsyncSession, coupon_id: uuid.UUID, body: CouponUpdate, actor: User
) -> CouponRead:
    coupon = await session.get(Coupon, coupon_id, with_for_update=True, populate_existing=True)
    if coupon is None:
        raise NotFoundError("Coupon not found.")
    before = _coupon_read(coupon).model_dump(mode="json")
    fields = body.model_fields_set
    if "is_active" in fields and body.is_active is not None:
        coupon.is_active = body.is_active
    if "max_uses" in fields:
        coupon.max_uses = body.max_uses
    if "expires_at" in fields:
        coupon.expires_at = body.expires_at
    if "note" in fields and body.note is not None:
        coupon.note = body.note
    if "plan_codes" in fields and body.plan_codes is not None:
        coupon.plan_codes = body.plan_codes
    if "applies_to_packs" in fields and body.applies_to_packs is not None:
        coupon.applies_to_packs = body.applies_to_packs
    if "intervals" in fields and body.intervals is not None:
        coupon.intervals = sorted({interval.value for interval in body.intervals})
    if "paddle_discount_id" in fields and body.paddle_discount_id is not None:
        value = body.paddle_discount_id.strip()
        coupon.provider_discount_ids = {"paddle": value} if value else {}
    await session.flush()
    await session.refresh(coupon)
    read = _coupon_read(coupon)
    audit(
        session,
        actor,
        "coupon.updated",
        target_type="coupon",
        target_id=coupon.id,
        before=before,
        after=read.model_dump(mode="json"),
    )
    await session.commit()
    return read


async def delete_coupon(session: AsyncSession, coupon_id: uuid.UUID, actor: User) -> None:
    coupon = await session.get(Coupon, coupon_id, with_for_update=True)
    if coupon is None:
        raise NotFoundError("Coupon not found.")
    if coupon.uses > 0:
        raise InvalidTransitionError(
            "A coupon that was used cannot be deleted; deactivate it.", {"reason": "used"}
        )
    audit(
        session,
        actor,
        "coupon.deleted",
        target_type="coupon",
        target_id=coupon.id,
        before={"code": coupon.code},
    )
    await session.delete(coupon)
    await session.commit()


async def transaction_by_id(
    session: AsyncSession, transaction_id: uuid.UUID
) -> AdminTransactionList:
    item = await session.get(BillingTransaction, transaction_id, populate_existing=True)
    if item is None:
        raise NotFoundError("Transaction not found.")
    return AdminTransactionList(
        transactions=await _transaction_rows(session, [item]), total=1, offset=0, limit=1
    )


async def subscriptions_csv(
    session: AsyncSession,
    *,
    plan_code: str | None,
    status: SubscriptionStatus | None,
    provider: BillingProviderName | None,
) -> str:
    rows: list[AdminSubscriptionRow] = []
    offset = 0
    while True:
        page = await list_subscriptions(
            session, plan_code=plan_code, status=status, provider=provider, offset=offset
        )
        rows.extend(page.subscriptions)
        offset += PAGE
        if offset >= page.total or offset >= 100_000:
            break
    return to_csv(
        (
            "created_at",
            "email",
            "provider",
            "external_id",
            "plan",
            "interval",
            "amount_usd",
            "status",
            "current_period_end",
            "cancel_at_period_end",
        ),
        [
            (
                row.created_at.isoformat(),
                row.email,
                row.provider.value,
                row.external_id,
                row.plan_code,
                row.interval.value,
                row.amount_usd,
                row.status.value,
                row.current_period_end.isoformat(),
                row.cancel_at_period_end,
            )
            for row in rows
        ],
    )
