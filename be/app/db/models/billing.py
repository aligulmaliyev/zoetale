"""M42: the catalog (plans, prices, packs, entitlements), the credit ledger, and what the
billing provider tells us (customers, subscriptions, transactions, webhook events,
checkout sessions). CLAUDE.md §5 "Plans and credits"."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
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


class Plan(IdMixin, TimestampMixin, Base):
    """A plan of the catalog. `name` and `description` are `{"en", "az"}`. A draft plan is
    shown with a "Draft" mark in the admin panel; `is_public` plans are offered to
    customers."""

    __tablename__ = "plans"
    __table_args__ = (UniqueConstraint("code", name="uq_plans_code"),)

    code: Mapped[str] = mapped_column(Text)
    name: Mapped[dict[str, str]] = mapped_column(JSONB)
    description: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_draft: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # M43: an archived plan is never offered again; its subscriptions keep it.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    prices: Mapped[list["PlanPrice"]] = relationship(
        back_populates="plan", lazy="selectin", order_by="PlanPrice.interval"
    )
    entitlements: Mapped[list["PlanEntitlement"]] = relationship(
        back_populates="plan", lazy="selectin", cascade="all, delete-orphan"
    )

    def entitlement(self, key: EntitlementKey) -> Any:
        for item in self.entitlements:
            if item.key is key:
                return item.value
        return None


class PlanPrice(IdMixin, TimestampMixin, Base):
    __tablename__ = "plan_prices"
    __table_args__ = (enum_check("interval", BillingInterval),)

    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), index=True
    )
    interval: Mapped[BillingInterval] = mapped_column(TextEnum(BillingInterval))
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(Text, default="USD", server_default="USD")
    # The provider's price id per provider: {"fake": ..., "paddle": ...}.
    provider_price_ids: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    plan: Mapped[Plan] = relationship(back_populates="prices", lazy="joined")


class PlanEntitlement(IdMixin, TimestampMixin, Base):
    __tablename__ = "plan_entitlements"
    __table_args__ = (
        enum_check("key", EntitlementKey),
        UniqueConstraint("plan_id", "key", name="uq_plan_entitlements_plan_id"),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"))
    key: Mapped[EntitlementKey] = mapped_column(TextEnum(EntitlementKey))
    value: Mapped[Any] = mapped_column(JSONB)

    plan: Mapped[Plan] = relationship(back_populates="entitlements")


class CreditPack(IdMixin, TimestampMixin, Base):
    __tablename__ = "credit_packs"
    __table_args__ = (UniqueConstraint("code", name="uq_credit_packs_code"),)

    code: Mapped[str] = mapped_column(Text)
    name: Mapped[dict[str, str]] = mapped_column(JSONB)
    credits: Mapped[int] = mapped_column(Integer)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    provider_price_ids: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CreditEntry(IdMixin, TimestampMixin, Base):
    """One change of a user's credits. Never updated or deleted; when the user is removed
    it stays without them (M51). The sum of `delta` per user and bucket is the cached
    balance on `users`."""

    __tablename__ = "credit_entries"
    __table_args__ = (
        enum_check("kind", CreditEntryKind),
        enum_check("bucket", CreditBucket),
        Index("ix_credit_entries_user_id_created_at", "user_id", "created_at"),
        # One monthly grant per subscription period.
        Index(
            "uq_credit_entries_grant_period",
            "subscription_id",
            "period_start",
            unique=True,
            postgresql_where="kind = 'grant_monthly'",
        ),
    )

    # M51: null once the user is removed: the ledger stays for accounting.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[CreditEntryKind] = mapped_column(TextEnum(CreditEntryKind))
    bucket: Mapped[CreditBucket] = mapped_column(TextEnum(CreditBucket))
    delta: Mapped[int] = mapped_column(Integer)
    job_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("billing_transactions.id", ondelete="SET NULL")
    )
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # An admin's grant or deduction.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str] = mapped_column(Text, default="", server_default="")


class BillingCustomer(IdMixin, TimestampMixin, Base):
    __tablename__ = "billing_customers"
    __table_args__ = (
        enum_check("provider", BillingProviderName),
        UniqueConstraint("provider", "user_id", name="uq_billing_customers_provider"),
        UniqueConstraint(
            "provider", "external_id", name="uq_billing_customers_provider_external_id"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[BillingProviderName] = mapped_column(TextEnum(BillingProviderName))
    external_id: Mapped[str] = mapped_column(Text)


class Subscription(IdMixin, TimestampMixin, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        enum_check("provider", BillingProviderName),
        enum_check("status", SubscriptionStatus),
        UniqueConstraint("provider", "external_id", name="uq_subscriptions_provider"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[BillingProviderName] = mapped_column(TextEnum(BillingProviderName))
    external_id: Mapped[str] = mapped_column(Text)
    plan_price_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plan_prices.id", ondelete="RESTRICT")
    )
    # A downgrade waits for the period's end.
    scheduled_plan_price_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("plan_prices.id", ondelete="SET NULL")
    )
    status: Mapped[SubscriptionStatus] = mapped_column(TextEnum(SubscriptionStatus))
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    past_due_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan_price: Mapped[PlanPrice] = relationship(foreign_keys=[plan_price_id], lazy="joined")


class BillingTransaction(IdMixin, TimestampMixin, Base):
    __tablename__ = "billing_transactions"
    __table_args__ = (
        enum_check("provider", BillingProviderName),
        enum_check("kind", TransactionKind),
        enum_check("status", TransactionStatus),
        UniqueConstraint("provider", "external_id", name="uq_billing_transactions_provider"),
    )

    # M51: null once the user is removed: payments stay for accounting.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    provider: Mapped[BillingProviderName] = mapped_column(TextEnum(BillingProviderName))
    external_id: Mapped[str] = mapped_column(Text)
    kind: Mapped[TransactionKind] = mapped_column(TextEnum(TransactionKind))
    status: Mapped[TransactionStatus] = mapped_column(TextEnum(TransactionStatus))
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(Text, default="USD", server_default="USD")
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    plan_price_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("plan_prices.id", ondelete="SET NULL")
    )
    credit_pack_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("credit_packs.id", ondelete="SET NULL")
    )
    credits: Mapped[int | None] = mapped_column(Integer)
    invoice_url: Mapped[str | None] = mapped_column(Text)
    billed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # M52: the start of the subscription period this payment paid (Paddle's
    # `billing_period.starts_at`); null for packs. A period's credits come with its payment.
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M52: the provider's refunds (Paddle adjustments) already applied, so one applied
    # twice changes nothing.
    refund_adjustment_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # M43: what has been refunded so far, and when an admin asked the provider for a refund
    # that has not come back yet (Paddle approves refunds).
    refunded_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal(0), server_default="0"
    )
    refund_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BillingEvent(IdMixin, TimestampMixin, Base):
    """Every webhook, stored before it is processed; `(provider, event_id)` is unique, so a
    replayed event is a no-op."""

    __tablename__ = "billing_events"
    __table_args__ = (
        enum_check("provider", BillingProviderName),
        UniqueConstraint("provider", "event_id", name="uq_billing_events_provider"),
    )

    provider: Mapped[BillingProviderName] = mapped_column(TextEnum(BillingProviderName))
    event_id: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)


class CheckoutSession(IdMixin, TimestampMixin, Base):
    """A checkout we opened: a plan price or a credit pack for a user. The fake provider's
    checkout page completes it; Paddle's overlay carries its id as custom data."""

    __tablename__ = "billing_checkout_sessions"
    __table_args__ = (
        enum_check("provider", BillingProviderName),
        enum_check("status", CheckoutStatus),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[BillingProviderName] = mapped_column(TextEnum(BillingProviderName))
    status: Mapped[CheckoutStatus] = mapped_column(TextEnum(CheckoutStatus))
    plan_price_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("plan_prices.id", ondelete="CASCADE")
    )
    credit_pack_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("credit_packs.id", ondelete="CASCADE")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M43: a coupon, and the amount after it (null: the price as listed).
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("coupons.id", ondelete="SET NULL")
    )
    amount_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class Coupon(IdMixin, TimestampMixin, Base):
    """M43: a promo code. With the fake provider it lowers the checkout's amount; with
    Paddle it names a Paddle discount (`provider_discount_ids`). `uses` grows when a checkout
    with it completes."""

    __tablename__ = "coupons"
    __table_args__ = (UniqueConstraint("code", name="uq_coupons_code"),)

    # Upper-case.
    code: Mapped[str] = mapped_column(Text)
    percent_off: Mapped[int | None] = mapped_column(Integer)
    amount_off_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # Empty: every plan.
    plan_codes: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    # M52: the billing intervals it applies to ("month", "year"). Empty: every interval.
    intervals: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    applies_to_packs: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    max_uses: Mapped[int | None] = mapped_column(Integer)
    uses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    provider_discount_ids: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
