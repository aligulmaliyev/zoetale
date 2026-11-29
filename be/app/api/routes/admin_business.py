"""M43 A: the admin panel's revenue, catalog, subscriptions, transactions, credits, and
coupons (`plans/milestones/M43/M43-decisions.md`). Like every `/admin` route: 404 without
an admin session."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminDep, SessionDep, SettingsDep
from app.api.routes.billing import BillingDep, BillingNameDep
from app.config import Settings
from app.db.enums import (
    BillingProviderName,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
)
from app.schemas.admin_business import (
    AdminCatalogRead,
    AdminCreditsRead,
    AdminSubscriptionDetail,
    AdminSubscriptionList,
    AdminTransactionList,
    BulkGrant,
    BulkGrantResult,
    CouponCreate,
    CouponRead,
    CouponUpdate,
    CreditChange,
    CreditCheckResult,
    PackCreate,
    PackReplace,
    PackUpdate,
    PlanCreate,
    PlanUpdate,
    PriceCreate,
    PriceIdsUpdate,
    RefundRequest,
    RevenueRead,
    SubscriptionActionRequest,
)
from app.services import admin_business

router = APIRouter(prefix="/admin", tags=["admin"])


def _day(value: date | None) -> datetime | None:
    return datetime.combine(value, time.min, tzinfo=UTC) if value is not None else None


def _day_after(value: date | None) -> datetime | None:
    return _day(value + timedelta(days=1)) if value is not None else None


def csv_response(body: str, name: str) -> Response:
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="zoetale-{name}.csv"'},
    )


# --- Revenue ---------------------------------------------------------------------------------


@router.get("/revenue")
async def read_revenue(admin: AdminDep, session: SessionDep, settings: SettingsDep) -> RevenueRead:
    return await admin_business.revenue(session, grace_days=settings.billing_grace_days)


# --- Catalog ---------------------------------------------------------------------------------


async def _catalog(
    session: AsyncSession, billing: BillingProviderName | None, settings: Settings
) -> AdminCatalogRead:
    return await admin_business.catalog(
        session,
        billing,
        credit_cost_usd=settings.credit_cost_usd,
        credits_per_video_minute=settings.credits_per_video_minute,
    )


@router.get("/catalog")
async def read_catalog(
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    return await _catalog(session, billing, settings)


@router.post("/catalog/plans", status_code=status.HTTP_201_CREATED)
async def create_plan(
    body: PlanCreate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    """A new plan, as a draft."""
    await admin_business.create_plan(session, body, admin)
    return await _catalog(session, billing, settings)


@router.patch("/catalog/plans/{plan_id}")
async def update_plan(
    plan_id: uuid.UUID,
    body: PlanUpdate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    """Names, order, state (draft, public, hidden, archived), and every entitlement."""
    await admin_business.update_plan(session, plan_id, body, admin)
    return await _catalog(session, billing, settings)


@router.post("/catalog/plans/{plan_id}/prices", status_code=status.HTTP_201_CREATED)
async def add_price(
    plan_id: uuid.UUID,
    body: PriceCreate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    """A new price row; the active one of the same interval is retired (its subscriptions
    keep it)."""
    await admin_business.add_price(session, plan_id, body, admin)
    return await _catalog(session, billing, settings)


@router.put("/catalog/prices/{price_id}/provider-ids")
async def set_price_ids(
    price_id: uuid.UUID,
    body: PriceIdsUpdate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    await admin_business.set_price_ids(session, price_id, body.provider_price_ids.as_dict(), admin)
    return await _catalog(session, billing, settings)


@router.post("/catalog/packs", status_code=status.HTTP_201_CREATED)
async def create_pack(
    body: PackCreate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    await admin_business.create_pack(session, body, admin)
    return await _catalog(session, billing, settings)


@router.patch("/catalog/packs/{pack_id}")
async def update_pack(
    pack_id: uuid.UUID,
    body: PackUpdate,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    await admin_business.update_pack(session, pack_id, body, admin)
    return await _catalog(session, billing, settings)


@router.post("/catalog/packs/{pack_id}/replace", status_code=status.HTTP_201_CREATED)
async def replace_pack(
    pack_id: uuid.UUID,
    body: PackReplace,
    admin: AdminDep,
    session: SessionDep,
    billing: BillingNameDep,
    settings: SettingsDep,
) -> AdminCatalogRead:
    """A new amount or credit count: a new pack, the old one no longer sold."""
    await admin_business.replace_pack(session, pack_id, body, admin)
    return await _catalog(session, billing, settings)


# --- Subscriptions ---------------------------------------------------------------------------


@router.get("/subscriptions")
async def list_subscriptions(
    admin: AdminDep,
    session: SessionDep,
    plan: Annotated[str | None, Query(max_length=40)] = None,
    subscription_status: Annotated[SubscriptionStatus | None, Query(alias="status")] = None,
    provider: BillingProviderName | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminSubscriptionList:
    return await admin_business.list_subscriptions(
        session, plan_code=plan, status=subscription_status, provider=provider, offset=offset
    )


@router.get("/subscriptions.csv", response_class=Response)
async def export_subscriptions(
    admin: AdminDep,
    session: SessionDep,
    plan: Annotated[str | None, Query(max_length=40)] = None,
    subscription_status: Annotated[SubscriptionStatus | None, Query(alias="status")] = None,
    provider: BillingProviderName | None = None,
) -> Response:
    return csv_response(
        await admin_business.subscriptions_csv(
            session, plan_code=plan, status=subscription_status, provider=provider
        ),
        "subscriptions",
    )


@router.get("/subscriptions/{subscription_id}")
async def read_subscription(
    subscription_id: uuid.UUID, admin: AdminDep, session: SessionDep, billing: BillingDep
) -> AdminSubscriptionDetail:
    return await admin_business.subscription_detail(session, subscription_id, billing)


@router.post("/subscriptions/{subscription_id}/actions")
async def act_on_subscription(
    subscription_id: uuid.UUID,
    body: SubscriptionActionRequest,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
    billing: BillingDep,
) -> AdminSubscriptionDetail:
    """Change plan, cancel (at the period's end or now), resume, pause, unpause, or extend,
    through the billing provider and its events."""
    await admin_business.act_on_subscription(
        session, subscription_id, body, billing, admin, grace_days=settings.billing_grace_days
    )
    return await admin_business.subscription_detail(session, subscription_id, billing)


# --- Transactions ----------------------------------------------------------------------------


@router.get("/transactions")
async def list_transactions(
    admin: AdminDep,
    session: SessionDep,
    kind: TransactionKind | None = None,
    transaction_status: Annotated[TransactionStatus | None, Query(alias="status")] = None,
    provider: BillingProviderName | None = None,
    email: Annotated[str, Query(max_length=200)] = "",
    date_from: date | None = None,
    date_to: date | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminTransactionList:
    return await admin_business.list_transactions(
        session,
        kind=kind,
        status=transaction_status,
        provider=provider,
        email=email,
        since=_day(date_from),
        until=_day_after(date_to),
        offset=offset,
    )


@router.get("/transactions.csv", response_class=Response)
async def export_transactions(
    admin: AdminDep,
    session: SessionDep,
    kind: TransactionKind | None = None,
    transaction_status: Annotated[TransactionStatus | None, Query(alias="status")] = None,
    provider: BillingProviderName | None = None,
    email: Annotated[str, Query(max_length=200)] = "",
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    return csv_response(
        await admin_business.transactions_csv(
            session,
            kind=kind,
            status=transaction_status,
            provider=provider,
            email=email,
            since=_day(date_from),
            until=_day_after(date_to),
        ),
        "transactions",
    )


@router.post("/transactions/{transaction_id}/refund")
async def refund_transaction(
    transaction_id: uuid.UUID,
    body: RefundRequest,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
    billing: BillingDep,
) -> AdminTransactionList:
    """A full refund (no amount) or a partial one, through the provider."""
    await admin_business.refund(
        session,
        transaction_id,
        body.amount_usd,
        billing,
        admin,
        grace_days=settings.billing_grace_days,
    )
    return await admin_business.transaction_by_id(session, transaction_id)


# --- Credits ---------------------------------------------------------------------------------


@router.get("/users/{user_id}/credits")
async def read_user_credits(
    user_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> AdminCreditsRead:
    return await admin_business.user_credits(session, user_id)


@router.post("/users/{user_id}/credits/grant")
async def grant_credits(
    user_id: uuid.UUID, body: CreditChange, admin: AdminDep, session: SessionDep
) -> AdminCreditsRead:
    await admin_business.grant_credits(session, user_id, body.credits, body.reason, admin)
    return await admin_business.user_credits(session, user_id)


@router.post("/users/{user_id}/credits/deduct")
async def deduct_credits(
    user_id: uuid.UUID, body: CreditChange, admin: AdminDep, session: SessionDep
) -> AdminCreditsRead:
    """409 when the user has fewer credits than that."""
    await admin_business.deduct_credits(session, user_id, body.credits, body.reason, admin)
    return await admin_business.user_credits(session, user_id)


@router.post("/credits/bulk-grant")
async def bulk_grant(body: BulkGrant, admin: AdminDep, session: SessionDep) -> BulkGrantResult:
    return await admin_business.bulk_grant(session, body.emails, body.credits, body.reason, admin)


@router.post("/credits/check")
async def check_credits(admin: AdminDep, session: SessionDep) -> CreditCheckResult:
    """Every user's cached balances against their ledger (changes nothing)."""
    return await admin_business.check_ledger(session)


@router.get("/credits.csv", response_class=Response)
async def export_credits(
    admin: AdminDep,
    session: SessionDep,
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    return csv_response(
        await admin_business.credits_csv(
            session, user_id=user_id, since=_day(date_from), until=_day_after(date_to)
        ),
        "credits",
    )


# --- Coupons ---------------------------------------------------------------------------------


@router.get("/coupons")
async def list_coupons(admin: AdminDep, session: SessionDep) -> list[CouponRead]:
    return await admin_business.list_coupons(session)


@router.post("/coupons", status_code=status.HTTP_201_CREATED)
async def create_coupon(body: CouponCreate, admin: AdminDep, session: SessionDep) -> CouponRead:
    return await admin_business.create_coupon(session, body, admin)


@router.patch("/coupons/{coupon_id}")
async def update_coupon(
    coupon_id: uuid.UUID, body: CouponUpdate, admin: AdminDep, session: SessionDep
) -> CouponRead:
    return await admin_business.update_coupon(session, coupon_id, body, admin)


@router.delete("/coupons/{coupon_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_coupon(coupon_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    """409 once used (deactivate it instead)."""
    await admin_business.delete_coupon(session, coupon_id, admin)
