"""M42: plans, credits, and billing for customers (credits only, never the cost behind
them; plan and pack prices are what the customer pays)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.db.enums import (
    BillingInterval,
    BillingMode,
    CheckoutStatus,
    CreditBucket,
    CreditEntryKind,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
)


class PlanPriceRead(BaseModel):
    id: uuid.UUID
    interval: BillingInterval
    amount_usd: Decimal
    currency: str
    # False while the price has no id at the configured payment provider.
    is_available: bool


class PlanRead(BaseModel):
    id: uuid.UUID
    code: str
    name: dict[str, str]
    description: dict[str, str]
    is_draft: bool
    prices: list[PlanPriceRead]
    entitlements: dict[str, Any]


class CreditPackRead(BaseModel):
    id: uuid.UUID
    code: str
    name: dict[str, str]
    credits: int
    amount_usd: Decimal
    currency: str
    is_available: bool


class CatalogRead(BaseModel):
    provider: BillingMode
    plans: list[PlanRead]
    packs: list[CreditPackRead]
    # The studio turns every cost (USD on the API) into credits with this factor.
    credit_cost_usd: Decimal
    credits_per_video_minute: int


class CreditBalanceRead(BaseModel):
    monthly: int
    lasting: int
    held: int
    available: int
    is_unlimited: bool


class SubscriptionRead(BaseModel):
    id: uuid.UUID
    status: SubscriptionStatus
    plan_code: str
    interval: BillingInterval
    amount_usd: Decimal
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    scheduled_plan_code: str | None
    scheduled_interval: BillingInterval | None
    past_due_since: datetime | None
    grace_ends_at: datetime | None


class BillingMeRead(BaseModel):
    plan_code: str
    plan_name: dict[str, str]
    entitlements: dict[str, Any]
    subscription: SubscriptionRead | None
    credits: CreditBalanceRead
    has_portal: bool


class CheckoutCreate(BaseModel):
    plan_price_id: uuid.UUID | None = None
    credit_pack_id: uuid.UUID | None = None
    # M43: a promo code (422 `coupon_invalid` when it cannot be used).
    coupon_code: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _one(self) -> "CheckoutCreate":
        if (self.plan_price_id is None) == (self.credit_pack_id is None):
            raise ValueError("Choose a plan price or a credit pack.")
        return self


class CheckoutStartRead(BaseModel):
    session_id: uuid.UUID
    kind: Literal["redirect", "paddle_overlay"]
    url: str | None
    client_token: str | None
    environment: str | None
    price_id: str | None
    custom_data: dict[str, str]
    # M43: Paddle.js's `discountId` (a coupon), or null.
    discount_id: str | None = None
    # M52: Paddle's overlay prefills it (receipts go to the account's address).
    customer_email: str | None = None


class CheckoutRead(BaseModel):
    id: uuid.UUID
    status: CheckoutStatus
    plan_code: str | None
    plan_name: dict[str, str] | None
    interval: BillingInterval | None
    pack_code: str | None
    pack_name: dict[str, str] | None
    credits: int | None
    amount_usd: Decimal
    currency: str
    # M43: the price before the coupon, and the coupon's code (null without one).
    list_amount_usd: Decimal | None = None
    coupon_code: str | None = None


class FakeCheckoutComplete(BaseModel):
    outcome: Literal["succeeds", "declined", "needs_verification"]


class PlanChange(BaseModel):
    plan_price_id: uuid.UUID


class PlanChangeRead(BaseModel):
    applies: Literal["now", "at_period_end"]
    billing: BillingMeRead


class PortalRead(BaseModel):
    url: str | None


class TransactionRead(BaseModel):
    id: uuid.UUID
    kind: TransactionKind
    status: TransactionStatus
    amount_usd: Decimal
    currency: str
    credits: int | None
    plan_code: str | None
    invoice_url: str | None
    billed_at: datetime


class TransactionList(BaseModel):
    items: list[TransactionRead]


class CreditEntryRead(BaseModel):
    id: uuid.UUID
    kind: CreditEntryKind
    bucket: CreditBucket
    delta: int
    job_id: uuid.UUID | None
    note: str
    created_at: datetime


class CreditEntryList(BaseModel):
    items: list[CreditEntryRead]


class FakeRenew(BaseModel):
    outcome: Literal["succeeds", "fails"] = "succeeds"


class AdminSubscriptionRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: SubscriptionStatus
    plan_code: str
    current_period_end: datetime
    cancel_at_period_end: bool


class WebhookAck(BaseModel):
    is_duplicate: bool = Field(description="The event was already stored.")
