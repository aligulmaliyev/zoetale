"""M43 A: the admin panel's revenue, catalog, subscriptions, transactions, credits, and
coupons (`plans/milestones/M43/M43-decisions.md`)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.db.enums import (
    BillingInterval,
    BillingMode,
    BillingProviderName,
    CreditBucket,
    CreditEntryKind,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
)

type PlanState = Literal["draft", "public", "hidden", "archived"]

# --- Revenue ---------------------------------------------------------------------------------


class PlanRevenue(BaseModel):
    plan_code: str
    active_subscriptions: int
    mrr_usd: Decimal
    revenue_month_usd: Decimal
    cost_month_usd: Decimal
    margin_month_usd: Decimal


class MonthRevenue(BaseModel):
    month: str
    revenue_usd: Decimal
    cost_usd: Decimal
    margin_usd: Decimal


class RevenueRead(BaseModel):
    mrr_usd: Decimal
    arr_usd: Decimal
    active_subscriptions: int
    paying_users: int
    arpu_usd: Decimal
    new_this_month: int
    churned_this_month: int
    trialing: int
    past_due: int
    pack_revenue_month_usd: Decimal
    refunds_month_usd: Decimal
    revenue_month_usd: Decimal
    cost_month_usd: Decimal
    margin_month_usd: Decimal
    by_plan: list[PlanRevenue]
    months: list[MonthRevenue]


# --- Catalog ---------------------------------------------------------------------------------


class AdminPriceRead(BaseModel):
    id: uuid.UUID
    interval: BillingInterval
    amount_usd: Decimal
    provider_price_ids: dict[str, str]
    is_active: bool
    subscription_count: int


class AdminPlanRead(BaseModel):
    id: uuid.UUID
    code: str
    name: dict[str, str]
    description: dict[str, str]
    sort: int
    state: PlanState
    prices: list[AdminPriceRead]
    entitlements: dict[str, Any]
    subscription_count: int


class AdminPackRead(BaseModel):
    id: uuid.UUID
    code: str
    name: dict[str, str]
    credits: int
    amount_usd: Decimal
    provider_price_ids: dict[str, str]
    is_active: bool
    sort: int


class CatalogWarning(BaseModel):
    code: Literal["missing_price_id", "no_active_price"]
    target_type: Literal["plan", "price", "pack"]
    target_id: uuid.UUID
    message: str


class AdminCatalogRead(BaseModel):
    provider: BillingMode
    plans: list[AdminPlanRead]
    packs: list[AdminPackRead]
    warnings: list[CatalogWarning]
    # What one credit costs the platform, and the credits a minute of finished video takes
    # about (the settings): the editor's margin estimates and "≈ N min".
    credit_cost_usd: Decimal
    credits_per_video_minute: int


class LocalizedText(BaseModel):
    en: str = Field(min_length=1, max_length=200)
    az: str = Field(min_length=1, max_length=200)


class LocalizedDescription(BaseModel):
    en: str = Field(default="", max_length=1000)
    az: str = Field(default="", max_length=1000)


class PlanCreate(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9-]{2,32}$")
    name: LocalizedText
    description: LocalizedDescription = LocalizedDescription()
    sort: int = Field(default=0, ge=0, le=1000)


class PlanUpdate(BaseModel):
    name: LocalizedText | None = None
    description: LocalizedDescription | None = None
    sort: int | None = Field(default=None, ge=0, le=1000)
    state: PlanState | None = None
    # Every entitlement key at once (null removes one).
    entitlements: dict[str, Any] | None = None


class ProviderIds(BaseModel):
    fake: str = Field(default="", max_length=200)
    paddle: str = Field(default="", max_length=200)

    def as_dict(self) -> dict[str, str]:
        return {key: value.strip() for key, value in self.model_dump().items() if value.strip()}


class PriceCreate(BaseModel):
    """A new price row; the plan's active price of the same interval is retired (kept for
    its subscriptions)."""

    interval: BillingInterval
    amount_usd: Decimal = Field(gt=0, le=100_000, decimal_places=2)
    provider_price_ids: ProviderIds = ProviderIds()


class PriceIdsUpdate(BaseModel):
    provider_price_ids: ProviderIds


class PackCreate(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9-]{2,40}$")
    name: LocalizedText
    credits: int = Field(gt=0, le=10_000_000)
    amount_usd: Decimal = Field(gt=0, le=100_000, decimal_places=2)
    provider_price_ids: ProviderIds = ProviderIds()
    sort: int = Field(default=0, ge=0, le=1000)


class PackUpdate(BaseModel):
    """Only names, order, availability, and provider ids change in place; a new amount or
    credit count is a new pack (`PackReplace`)."""

    name: LocalizedText | None = None
    sort: int | None = Field(default=None, ge=0, le=1000)
    is_active: bool | None = None
    provider_price_ids: ProviderIds | None = None


class PackReplace(BaseModel):
    credits: int = Field(gt=0, le=10_000_000)
    amount_usd: Decimal = Field(gt=0, le=100_000, decimal_places=2)
    provider_price_ids: ProviderIds = ProviderIds()


# --- Subscriptions ---------------------------------------------------------------------------


class AdminSubscriptionRow(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str | None
    provider: BillingProviderName
    external_id: str
    plan_code: str
    interval: BillingInterval
    amount_usd: Decimal
    status: SubscriptionStatus
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    scheduled_plan_code: str | None
    created_at: datetime


class AdminSubscriptionList(BaseModel):
    subscriptions: list[AdminSubscriptionRow]
    total: int
    offset: int
    limit: int


class BillingEventRead(BaseModel):
    id: uuid.UUID
    event_id: str
    event_type: str
    created_at: datetime
    processed_at: datetime | None
    error_message: str | None


class AdminTransactionRow(BaseModel):
    id: uuid.UUID
    # M51: null once the user is removed (the payment stays).
    user_id: uuid.UUID | None
    email: str | None
    provider: BillingProviderName
    external_id: str
    kind: TransactionKind
    status: TransactionStatus
    amount_usd: Decimal
    refunded_usd: Decimal
    refund_requested_at: datetime | None
    credits: int | None
    item_code: str | None
    invoice_url: str | None
    billed_at: datetime


class AdminSubscriptionDetail(AdminSubscriptionRow):
    events: list[BillingEventRead]
    transactions: list[AdminTransactionRow]
    can_renew: bool


type SubscriptionAction = Literal[
    "change_plan", "cancel_at_period_end", "cancel_now", "resume", "pause", "unpause", "extend"
]


class SubscriptionActionRequest(BaseModel):
    action: SubscriptionAction
    plan_price_id: uuid.UUID | None = None
    days: int | None = Field(default=None, ge=1, le=90)

    @model_validator(mode="after")
    def _needs(self) -> "SubscriptionActionRequest":
        if self.action == "change_plan" and self.plan_price_id is None:
            raise ValueError("Choose the new price.")
        if self.action == "extend" and self.days is None:
            raise ValueError("Say how many days to add.")
        return self


# --- Transactions ----------------------------------------------------------------------------


class AdminTransactionList(BaseModel):
    transactions: list[AdminTransactionRow]
    total: int
    offset: int
    limit: int


class RefundRequest(BaseModel):
    """Null: the whole amount still unrefunded."""

    amount_usd: Decimal | None = Field(default=None, gt=0, decimal_places=2)


# --- Credits ---------------------------------------------------------------------------------


class AdminCreditEntry(BaseModel):
    id: uuid.UUID
    kind: CreditEntryKind
    bucket: CreditBucket
    delta: int
    note: str
    job_id: uuid.UUID | None
    transaction_id: uuid.UUID | None
    actor_email: str | None
    created_at: datetime


class AdminCreditsRead(BaseModel):
    monthly: int
    lasting: int
    held: int
    available: int
    is_unlimited: bool
    entries: list[AdminCreditEntry]


class CreditChange(BaseModel):
    credits: int = Field(gt=0, le=10_000_000)
    reason: str = Field(min_length=3, max_length=200)


class BulkGrant(CreditChange):
    emails: list[str] = Field(min_length=1, max_length=500)


class BulkGrantResult(BaseModel):
    granted: int
    skipped: list[str]


class CreditDrift(BaseModel):
    user_id: uuid.UUID
    email: str | None
    cached_monthly: int
    ledger_monthly: int
    cached_lasting: int
    ledger_lasting: int


class CreditCheckResult(BaseModel):
    checked: int
    drift: list[CreditDrift]


# --- Coupons ---------------------------------------------------------------------------------


class CouponRead(BaseModel):
    id: uuid.UUID
    code: str
    percent_off: int | None
    amount_off_usd: Decimal | None
    plan_codes: list[str]
    # M52: empty means every interval.
    intervals: list[BillingInterval]
    applies_to_packs: bool
    max_uses: int | None
    uses: int
    expires_at: datetime | None
    is_active: bool
    provider_discount_ids: dict[str, str]
    note: str
    created_at: datetime


class CouponCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9-]{3,32}$")
    percent_off: int | None = Field(default=None, ge=1, le=100)
    amount_off_usd: Decimal | None = Field(default=None, gt=0, le=10_000, decimal_places=2)
    plan_codes: list[str] = Field(default_factory=list, max_length=20)
    intervals: list[BillingInterval] = Field(default_factory=list, max_length=2)
    applies_to_packs: bool = False
    max_uses: int | None = Field(default=None, ge=1, le=1_000_000)
    expires_at: datetime | None = None
    paddle_discount_id: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _one_discount(self) -> "CouponCreate":
        if (self.percent_off is None) == (self.amount_off_usd is None):
            raise ValueError("Give a percentage or an amount off, not both.")
        return self


class CouponUpdate(BaseModel):
    is_active: bool | None = None
    max_uses: int | None = Field(default=None, ge=1, le=1_000_000)
    expires_at: datetime | None = None
    paddle_discount_id: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)
    plan_codes: list[str] | None = Field(default=None, max_length=20)
    intervals: list[BillingInterval] | None = Field(default=None, max_length=2)
    applies_to_packs: bool | None = None
