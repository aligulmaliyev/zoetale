"""M42: `/billing/*` for customers (credits and plans), the providers' webhooks (public,
signed), and the fake provider's fast-forward for admins."""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.api.deps import MemberDep, SessionDep, SettingsDep
from app.db.enums import BillingProviderName, billing_mode
from app.db.models.billing import (
    BillingCustomer,
    BillingTransaction,
    Coupon,
    CreditPack,
    Plan,
    PlanPrice,
    Subscription,
)
from app.db.models.user import User
from app.errors import BillingUnavailableError, InvalidInputError, NotFoundError
from app.providers.billing import BillingProvider, FakeBillingProvider, WebhookSignatureError
from app.schemas.billing import (
    AdminSubscriptionRead,
    BillingMeRead,
    CatalogRead,
    CheckoutCreate,
    CheckoutRead,
    CheckoutStartRead,
    CreditBalanceRead,
    CreditEntryList,
    CreditEntryRead,
    CreditPackRead,
    FakeCheckoutComplete,
    FakeRenew,
    PlanChange,
    PlanChangeRead,
    PlanPriceRead,
    PlanRead,
    PortalRead,
    SubscriptionRead,
    TransactionList,
    TransactionRead,
    WebhookAck,
)
from app.services import billing_service, credits
from app.services.entitlements import FREE_PLAN_CODE, DefaultLimits, entitlements

router = APIRouter(prefix="/billing", tags=["billing"])
webhooks_router = APIRouter(prefix="/billing/webhooks", tags=["billing"])
admin_router = APIRouter(prefix="/admin/billing", tags=["admin"])


def get_billing_provider(request: Request) -> BillingProvider:
    """The configured provider; M48: `503 billing_unavailable` while billing is off."""
    provider: BillingProvider | None = request.app.state.billing_provider
    if provider is None:
        raise BillingUnavailableError("Payments are not open yet.")
    return provider


def get_billing_name(request: Request) -> BillingProviderName | None:
    """The configured provider's name, or None while billing is off (M48): for the routes
    that only show the catalog and the balance."""
    provider: BillingProvider | None = request.app.state.billing_provider
    return provider.name if provider is not None else None


BillingDep = Annotated[BillingProvider, Depends(get_billing_provider)]
BillingNameDep = Annotated[BillingProviderName | None, Depends(get_billing_name)]


def _fake(billing: BillingProvider) -> FakeBillingProvider:
    """The fake provider's own routes do not exist with another provider."""
    if not isinstance(billing, FakeBillingProvider):
        raise NotFoundError("Not found.")
    return billing


def _is_sold(item: PlanPrice | CreditPack, provider: BillingProviderName | None) -> bool:
    return provider is not None and billing_service.external_price_id(item, provider) is not None


def _price_read(price: PlanPrice, provider: BillingProviderName | None) -> PlanPriceRead:
    return PlanPriceRead(
        id=price.id,
        interval=price.interval,
        amount_usd=price.amount_usd,
        currency=price.currency,
        is_available=_is_sold(price, provider),
    )


def _plan_read(plan: Plan, provider: BillingProviderName | None) -> PlanRead:
    return PlanRead(
        id=plan.id,
        code=plan.code,
        name=plan.name,
        description=plan.description,
        is_draft=plan.is_draft,
        prices=[_price_read(price, provider) for price in plan.prices if price.is_active],
        entitlements={item.key.value: item.value for item in plan.entitlements},
    )


def _pack_read(pack: CreditPack, provider: BillingProviderName | None) -> CreditPackRead:
    return CreditPackRead(
        id=pack.id,
        code=pack.code,
        name=pack.name,
        credits=pack.credits,
        amount_usd=pack.amount_usd,
        currency="USD",
        is_available=_is_sold(pack, provider),
    )


async def build_catalog(
    session: SessionDep, settings: SettingsDep, provider: BillingProviderName | None
) -> CatalogRead:
    """The public plans and the credit packs: `/billing/catalog` and, signed out,
    `/public/catalog` (M44)."""
    return CatalogRead(
        provider=billing_mode(provider),
        plans=[_plan_read(plan, provider) for plan in await billing_service.public_plans(session)],
        packs=[_pack_read(pack, provider) for pack in await billing_service.active_packs(session)],
        credit_cost_usd=settings.credit_cost_usd,
        credits_per_video_minute=settings.credits_per_video_minute,
    )


@router.get("/catalog")
async def read_catalog(
    session: SessionDep, settings: SettingsDep, billing: BillingNameDep
) -> CatalogRead:
    """The public plans and the credit packs."""
    return await build_catalog(session, settings, billing)


async def _subscription_read(
    session: SessionDep, subscription: Subscription, grace_days: int
) -> SubscriptionRead:
    price = subscription.plan_price
    scheduled = (
        await session.get(PlanPrice, subscription.scheduled_plan_price_id)
        if subscription.scheduled_plan_price_id is not None
        else None
    )
    return SubscriptionRead(
        id=subscription.id,
        status=subscription.status,
        plan_code=price.plan.code,
        interval=price.interval,
        amount_usd=price.amount_usd,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        cancel_at_period_end=subscription.cancel_at_period_end,
        scheduled_plan_code=scheduled.plan.code if scheduled is not None else None,
        scheduled_interval=scheduled.interval if scheduled is not None else None,
        past_due_since=subscription.past_due_since,
        grace_ends_at=(
            subscription.past_due_since + timedelta(days=grace_days)
            if subscription.past_due_since is not None
            else None
        ),
    )


async def billing_me(
    session: SessionDep, user: User, settings: SettingsDep, provider: BillingProviderName | None
) -> BillingMeRead:
    resolved = await entitlements(session, user, DefaultLimits.from_settings(settings))
    plan_code = resolved.plan_code or FREE_PLAN_CODE
    plan = await session.scalar(select(Plan).where(Plan.code == plan_code))
    subscription = await billing_service.live_subscription(session, user.id)
    current = await credits.balance(session, user.id, credits.current_pricing())
    has_customer = await session.scalar(
        select(BillingCustomer.id).where(
            BillingCustomer.user_id == user.id, BillingCustomer.provider == provider
        )
    )
    return BillingMeRead(
        plan_code=plan_code,
        plan_name=plan.name if plan is not None else {"en": "Free", "az": "Pulsuz"},
        entitlements={
            "monthly_credits": resolved.monthly_credits,
            "one_time_credits": resolved.one_time_credits,
            "storage_quota_bytes": resolved.storage_quota_bytes,
            "job_concurrency": resolved.job_concurrency,
            "video_concurrency": resolved.video_concurrency,
            "max_render_resolution": resolved.max_render_resolution,
            "end_card": resolved.end_card,
            "priority": resolved.priority,
        },
        subscription=(
            await _subscription_read(session, subscription, settings.billing_grace_days)
            if subscription is not None
            else None
        ),
        credits=CreditBalanceRead(
            monthly=current.monthly,
            lasting=current.lasting,
            held=current.held,
            available=current.available,
            is_unlimited=credits.is_unlimited(user),
        ),
        has_portal=provider is BillingProviderName.paddle and has_customer is not None,
    )


@router.get("/me")
async def read_billing_me(
    user: MemberDep, session: SessionDep, settings: SettingsDep, billing: BillingNameDep
) -> BillingMeRead:
    """The user's plan, subscription, and credits (also while billing is off)."""
    return await billing_me(session, user, settings, billing)


@router.post("/checkout")
async def create_checkout(
    body: CheckoutCreate, user: MemberDep, session: SessionDep, billing: BillingDep
) -> CheckoutStartRead:
    """Start a checkout for a plan price (no live plan yet) or a credit pack."""
    checkout, start = await billing_service.start_checkout(
        session,
        billing,
        user,
        plan_price_id=body.plan_price_id,
        credit_pack_id=body.credit_pack_id,
        coupon_code=body.coupon_code,
    )
    await session.commit()
    return CheckoutStartRead(
        session_id=checkout.id,
        kind=start.kind,
        url=start.url,
        client_token=start.client_token,
        environment=start.environment,
        price_id=start.price_id,
        custom_data=start.custom_data,
        discount_id=start.discount_id,
        customer_email=start.customer_email,
    )


async def _checkout_read(session: SessionDep, user: User, checkout_id: uuid.UUID) -> CheckoutRead:
    checkout, price, pack = await billing_service.get_checkout(session, user, checkout_id)
    listed = price.amount_usd if price is not None else pack.amount_usd if pack else Decimal(0)
    coupon = await session.get(Coupon, checkout.coupon_id) if checkout.coupon_id else None
    return CheckoutRead(
        id=checkout.id,
        status=checkout.status,
        plan_code=price.plan.code if price is not None else None,
        plan_name=price.plan.name if price is not None else None,
        interval=price.interval if price is not None else None,
        pack_code=pack.code if pack is not None else None,
        pack_name=pack.name if pack is not None else None,
        credits=pack.credits if pack is not None else None,
        amount_usd=checkout.amount_usd if checkout.amount_usd is not None else listed,
        currency="USD",
        list_amount_usd=listed if checkout.amount_usd is not None else None,
        coupon_code=coupon.code if coupon is not None else None,
    )


@router.get("/checkout/{checkout_id}")
async def read_checkout(
    checkout_id: uuid.UUID, user: MemberDep, session: SessionDep
) -> CheckoutRead:
    """A checkout of the user's (404 for anyone else's)."""
    return await _checkout_read(session, user, checkout_id)


@router.post("/fake/sessions/{checkout_id}/complete")
async def complete_fake_checkout(
    checkout_id: uuid.UUID,
    body: FakeCheckoutComplete,
    user: MemberDep,
    session: SessionDep,
    settings: SettingsDep,
    billing: BillingDep,
) -> CheckoutRead:
    """The fake checkout page's buttons (404 with a real provider)."""
    await billing_service.complete_fake_checkout(
        session,
        _fake(billing),
        user,
        checkout_id,
        body.outcome,
        grace_days=settings.billing_grace_days,
    )
    await session.commit()
    return await _checkout_read(session, user, checkout_id)


@router.post("/subscription/change")
async def change_plan(
    body: PlanChange,
    user: MemberDep,
    session: SessionDep,
    settings: SettingsDep,
    billing: BillingDep,
) -> PlanChangeRead:
    """Upgrade now, or downgrade at the period's end."""
    applies = await billing_service.change_plan(
        session, billing, user, body.plan_price_id, grace_days=settings.billing_grace_days
    )
    await session.commit()
    return PlanChangeRead(
        applies=applies, billing=await billing_me(session, user, settings, billing.name)
    )


@router.post("/subscription/cancel")
async def cancel_subscription(
    user: MemberDep, session: SessionDep, settings: SettingsDep, billing: BillingDep
) -> BillingMeRead:
    """Cancel at the period's end."""
    await billing_service.cancel(session, billing, user, grace_days=settings.billing_grace_days)
    await session.commit()
    return await billing_me(session, user, settings, billing.name)


@router.post("/subscription/resume")
async def resume_subscription(
    user: MemberDep, session: SessionDep, settings: SettingsDep, billing: BillingDep
) -> BillingMeRead:
    """Keep the plan after all (clears a scheduled cancellation)."""
    await billing_service.resume(session, billing, user, grace_days=settings.billing_grace_days)
    await session.commit()
    return await billing_me(session, user, settings, billing.name)


@router.get("/portal")
async def read_portal(user: MemberDep, session: SessionDep, billing: BillingDep) -> PortalRead:
    """Paddle's customer portal (payment method, invoices); null with the fake provider."""
    return PortalRead(url=await billing_service.portal_url(session, billing, user))


def _transaction_read(
    transaction: BillingTransaction, plans: dict[uuid.UUID, str]
) -> TransactionRead:
    return TransactionRead(
        id=transaction.id,
        kind=transaction.kind,
        status=transaction.status,
        amount_usd=transaction.amount_usd,
        currency=transaction.currency,
        credits=transaction.credits,
        plan_code=plans.get(transaction.plan_price_id) if transaction.plan_price_id else None,
        invoice_url=billing_service.invoice_path(transaction),
        billed_at=transaction.billed_at,
    )


@router.get("/transactions")
async def list_transactions(user: MemberDep, session: SessionDep) -> TransactionList:
    """The user's payments, newest first."""
    items = await billing_service.transactions_of(session, user.id)
    price_ids = {item.plan_price_id for item in items if item.plan_price_id is not None}
    plans = (
        {
            price_id: code
            for price_id, code in (
                await session.execute(
                    select(PlanPrice.id, Plan.code)
                    .join(Plan, Plan.id == PlanPrice.plan_id)
                    .where(PlanPrice.id.in_(price_ids))
                )
            ).all()
        }
        if price_ids
        else {}
    )
    return TransactionList(items=[_transaction_read(item, plans) for item in items])


@router.get(
    "/transactions/{transaction_id}/invoice",
    status_code=303,
    response_class=RedirectResponse,
    responses={303: {"description": "To the invoice PDF"}},
)
async def open_invoice(
    transaction_id: uuid.UUID, user: MemberDep, session: SessionDep, billing: BillingDep
) -> RedirectResponse:
    """M52: the invoice of one of the user's payments (Paddle's link lasts an hour, so it is
    asked for now)."""
    url = await billing_service.invoice_url_of(session, billing, user, transaction_id)
    return RedirectResponse(url, status_code=303)


@router.get("/credits")
async def list_credit_entries(user: MemberDep, session: SessionDep) -> CreditEntryList:
    """The user's credit history, newest first (the last 100 entries)."""
    return CreditEntryList(
        items=[
            CreditEntryRead(
                id=entry.id,
                kind=entry.kind,
                bucket=entry.bucket,
                delta=entry.delta,
                job_id=entry.job_id,
                note=entry.note,
                created_at=entry.created_at,
            )
            for entry in await billing_service.credit_history(session, user.id)
        ]
    )


@webhooks_router.post("/{provider}")
async def receive_webhook(
    provider: str, request: Request, session: SessionDep, settings: SettingsDep, billing: BillingDep
) -> WebhookAck:
    """A provider's signed event (no sign-in). 404 for a provider this server does not
    use; 400 for a bad signature. Stored once; a replay is a no-op."""
    if provider != billing.name.value:
        raise NotFoundError("Not found.")
    body = await request.body()
    try:
        result = await billing_service.handle_webhook(
            session, billing, request.headers, body, grace_days=settings.billing_grace_days
        )
    except WebhookSignatureError as error:
        raise InvalidInputError(str(error), {"reason": "bad_signature"}) from None
    await session.commit()
    return WebhookAck(is_duplicate=result.is_duplicate)


@admin_router.post("/subscriptions/{subscription_id}/renew")
async def renew_subscription(
    subscription_id: uuid.UUID,
    body: FakeRenew,
    session: SessionDep,
    settings: SettingsDep,
    billing: BillingDep,
) -> AdminSubscriptionRead:
    """Development: the fake subscription's next renewal, now (404 with a real provider)."""
    subscription = await billing_service.renew_fake(
        session,
        _fake(billing),
        subscription_id,
        body.outcome,
        grace_days=settings.billing_grace_days,
    )
    await session.commit()
    return AdminSubscriptionRead(
        id=subscription.id,
        user_id=subscription.user_id,
        status=subscription.status,
        plan_code=subscription.plan_price.plan.code,
        current_period_end=subscription.current_period_end,
        cancel_at_period_end=subscription.cancel_at_period_end,
    )
