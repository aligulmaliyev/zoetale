"""Plans, credits, and subscriptions (M42 A-C)

Revision ID: 0057
Revises: 0056
Create Date: 2026-11-21 03:39:03.886561

The catalog (`plans`, `plan_prices`, `plan_entitlements`, `credit_packs`), seeded with the
draft catalog of the M42 plan (every plan a draft until the user sets the final prices);
the credit ledger (`credit_entries`) and the cached balances and plan on `users`; the
billing provider's customers, subscriptions, transactions, webhook events, and checkout
sessions; each job's reserved credits. Every existing user gets the Free plan's one-time
250 credits (a `grant_once` entry). `voice_replacements.reason` allows `platform_key`.
Only additions; the downgrade removes them.
"""

import json
import uuid
from collections.abc import Sequence
from decimal import Decimal

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

_GIB = 1024**3
# code, names (en, az), sort, monthly USD, yearly USD, entitlements
_PLANS = [
    (
        "free", ("Free", "Pulsuz"), 0, None, None,
        {"monthly_credits": 0, "one_time_credits": 250, "storage_quota_bytes": 2 * _GIB,
         "job_concurrency": 1, "video_concurrency": 1, "max_render_resolution": "720p",
         "end_card": True, "priority": 0},
    ),
    (
        "starter", ("Starter", "Starter"), 1, "12.00", "120.00",
        {"monthly_credits": 1200, "one_time_credits": 0, "storage_quota_bytes": 15 * _GIB,
         "job_concurrency": 2, "video_concurrency": 2, "max_render_resolution": "1080p",
         "end_card": False, "priority": 0},
    ),
    (
        "creator", ("Creator", "Creator"), 2, "29.00", "290.00",
        {"monthly_credits": 3500, "one_time_credits": 0, "storage_quota_bytes": 40 * _GIB,
         "job_concurrency": 2, "video_concurrency": 2, "max_render_resolution": "1080p",
         "end_card": False, "priority": 0},
    ),
    (
        "pro", ("Pro", "Pro"), 3, "69.00", "690.00",
        {"monthly_credits": 9000, "one_time_credits": 0, "storage_quota_bytes": 100 * _GIB,
         "job_concurrency": 3, "video_concurrency": 3, "max_render_resolution": "1080p",
         "end_card": False, "priority": 1},
    ),
]  # fmt: skip
_PACKS = [
    ("credits_1000", ("1,000 credits", "1 000 kredit"), 1000, "12.00", 0),
    ("credits_3000", ("3,000 credits", "3 000 kredit"), 3000, "33.00", 1),
]
_FREE_ONE_TIME_CREDITS = 250
_OLD_REASONS = "'edge_tts_removed', 'api_key_changed', 'tts_provider_changed'"
_NEW_REASONS = _OLD_REASONS + ", 'platform_key'"


def _replace_reason_check(reasons: str) -> None:
    op.drop_constraint(
        op.f("ck_voice_replacements_reason_valid"), "voice_replacements", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_voice_replacements_reason_valid"), "voice_replacements", f"reason IN ({reasons})"
    )


def _seed() -> None:
    connection = op.get_bind()
    for code, (name_en, name_az), sort, monthly, yearly, entitlements in _PLANS:
        plan_id = uuid.uuid4()
        connection.execute(
            sa.text(
                "INSERT INTO plans (id, code, name, description, is_public, is_draft, sort) "
                "VALUES (:id, :code, CAST(:name AS jsonb), '{}', true, true, :sort)"
            ),
            {
                "id": plan_id,
                "code": code,
                "name": json.dumps({"en": name_en, "az": name_az}),
                "sort": sort,
            },
        )
        for interval, amount in (("month", monthly), ("year", yearly)):
            if amount is None:
                continue
            connection.execute(
                sa.text(
                    "INSERT INTO plan_prices (id, plan_id, interval, amount_usd, currency, "
                    "provider_price_ids, is_active) VALUES (:id, :plan_id, :interval, "
                    ":amount, 'USD', CAST(:ids AS jsonb), true)"
                ),
                {
                    "id": uuid.uuid4(),
                    "plan_id": plan_id,
                    "interval": interval,
                    "amount": Decimal(amount),
                    "ids": json.dumps({"fake": f"fake_{code}_{interval}"}),
                },
            )
        for key, value in entitlements.items():
            connection.execute(
                sa.text(
                    "INSERT INTO plan_entitlements (id, plan_id, key, value) "
                    "VALUES (:id, :plan_id, :key, CAST(:value AS jsonb))"
                ),
                {"id": uuid.uuid4(), "plan_id": plan_id, "key": key, "value": json.dumps(value)},
            )
    for code, (name_en, name_az), credits, amount, sort in _PACKS:
        connection.execute(
            sa.text(
                "INSERT INTO credit_packs (id, code, name, credits, amount_usd, "
                "provider_price_ids, is_active, sort) VALUES (:id, :code, CAST(:name AS jsonb), "
                ":credits, :amount, CAST(:ids AS jsonb), true, :sort)"
            ),
            {
                "id": uuid.uuid4(),
                "code": code,
                "name": json.dumps({"en": name_en, "az": name_az}),
                "credits": credits,
                "amount": Decimal(amount),
                "ids": json.dumps({"fake": f"fake_pack_{code}"}),
                "sort": sort,
            },
        )
    # Jobs that ended before credits existed are never charged.
    connection.execute(
        sa.text(
            "UPDATE jobs SET credits_settled_at = now() WHERE status IN ('succeeded', 'failed')"
        )
    )
    # The Free plan's one-time credits for every user who exists now.
    connection.execute(
        sa.text(
            "INSERT INTO credit_entries (id, user_id, kind, bucket, delta, note) "
            "SELECT gen_random_uuid(), id, 'grant_once', 'lasting', :credits, "
            "'Free plan (existing account)' FROM users WHERE status <> 'deleting'"
        ),
        {"credits": _FREE_ONE_TIME_CREDITS},
    )
    connection.execute(
        sa.text("UPDATE users SET credits_lasting = :credits WHERE status <> 'deleting'"),
        {"credits": _FREE_ONE_TIME_CREDITS},
    )  # fmt: skip


# revision identifiers, used by Alembic.
revision: str = "0057"
down_revision: str | Sequence[str] | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "billing_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('fake', 'paddle')", name=op.f("ck_billing_events_provider_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_events")),
        sa.UniqueConstraint("provider", "event_id", name="uq_billing_events_provider"),
    )
    op.create_table(
        "credit_packs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("amount_usd", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "provider_price_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_packs")),
        sa.UniqueConstraint("code", name="uq_credit_packs_code"),
    )
    op.create_table(
        "plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "description",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("is_public", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("is_draft", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plans")),
        sa.UniqueConstraint("code", name="uq_plans_code"),
    )
    op.create_table(
        "plan_entitlements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "key IN ("
            + ", ".join(
                [
                    "'monthly_credits'",
                    "'one_time_credits'",
                    "'storage_quota_bytes'",
                    "'job_concurrency'",
                    "'video_concurrency'",
                    "'max_render_resolution'",
                    "'end_card'",
                    "'priority'",
                ]
            )
            + ")",
            name=op.f("ck_plan_entitlements_key_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["plans.id"],
            name=op.f("fk_plan_entitlements_plan_id_plans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_entitlements")),
        sa.UniqueConstraint("plan_id", "key", name="uq_plan_entitlements_plan_id"),
    )
    op.create_table(
        "plan_prices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("interval", sa.Text(), nullable=False),
        sa.Column("amount_usd", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("currency", sa.Text(), server_default="USD", nullable=False),
        sa.Column(
            "provider_price_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "interval IN ('month', 'year')", name=op.f("ck_plan_prices_interval_valid")
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["plans.id"], name=op.f("fk_plan_prices_plan_id_plans"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_prices")),
    )
    op.create_index(op.f("ix_plan_prices_plan_id"), "plan_prices", ["plan_id"], unique=False)
    op.create_table(
        "billing_checkout_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("plan_price_id", sa.Uuid(), nullable=True),
        sa.Column("credit_pack_id", sa.Uuid(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('fake', 'paddle')",
            name=op.f("ck_billing_checkout_sessions_provider_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'completed', 'failed')",
            name=op.f("ck_billing_checkout_sessions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["credit_pack_id"],
            ["credit_packs.id"],
            name=op.f("fk_billing_checkout_sessions_credit_pack_id_credit_packs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"],
            ["plan_prices.id"],
            name=op.f("fk_billing_checkout_sessions_plan_price_id_plan_prices"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_billing_checkout_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_checkout_sessions")),
    )
    op.create_index(
        op.f("ix_billing_checkout_sessions_user_id"),
        "billing_checkout_sessions",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "billing_customers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('fake', 'paddle')", name=op.f("ck_billing_customers_provider_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_billing_customers_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_customers")),
        sa.UniqueConstraint(
            "provider", "external_id", name="uq_billing_customers_provider_external_id"
        ),
        sa.UniqueConstraint("provider", "user_id", name="uq_billing_customers_provider"),
    )
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("plan_price_id", sa.Uuid(), nullable=False),
        sa.Column("scheduled_plan_price_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_at_period_end", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("past_due_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('fake', 'paddle')", name=op.f("ck_subscriptions_provider_valid")
        ),
        sa.CheckConstraint(
            "status IN ('trialing', 'active', 'past_due', 'paused', 'canceled')",
            name=op.f("ck_subscriptions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"],
            ["plan_prices.id"],
            name=op.f("fk_subscriptions_plan_price_id_plan_prices"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_plan_price_id"],
            ["plan_prices.id"],
            name=op.f("fk_subscriptions_scheduled_plan_price_id_plan_prices"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_subscriptions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscriptions")),
        sa.UniqueConstraint("provider", "external_id", name="uq_subscriptions_provider"),
    )
    op.create_index(op.f("ix_subscriptions_user_id"), "subscriptions", ["user_id"], unique=False)
    op.create_table(
        "billing_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("amount_usd", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("currency", sa.Text(), server_default="USD", nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("plan_price_id", sa.Uuid(), nullable=True),
        sa.Column("credit_pack_id", sa.Uuid(), nullable=True),
        sa.Column("credits", sa.Integer(), nullable=True),
        sa.Column("invoice_url", sa.Text(), nullable=True),
        sa.Column("billed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('subscription', 'credit_pack')",
            name=op.f("ck_billing_transactions_kind_valid"),
        ),
        sa.CheckConstraint(
            "provider IN ('fake', 'paddle')", name=op.f("ck_billing_transactions_provider_valid")
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'failed', 'refunded')",
            name=op.f("ck_billing_transactions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["credit_pack_id"],
            ["credit_packs.id"],
            name=op.f("fk_billing_transactions_credit_pack_id_credit_packs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"],
            ["plan_prices.id"],
            name=op.f("fk_billing_transactions_plan_price_id_plan_prices"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["subscriptions.id"],
            name=op.f("fk_billing_transactions_subscription_id_subscriptions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_billing_transactions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_transactions")),
        sa.UniqueConstraint("provider", "external_id", name="uq_billing_transactions_provider"),
    )
    op.create_index(
        op.f("ix_billing_transactions_user_id"), "billing_transactions", ["user_id"], unique=False
    )
    op.create_table(
        "credit_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("bucket", sa.Text(), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("transaction_id", sa.Uuid(), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "bucket IN ('monthly', 'lasting')", name=op.f("ck_credit_entries_bucket_valid")
        ),
        sa.CheckConstraint(
            "kind IN ("
            + ", ".join(
                [
                    "'grant_monthly'",
                    "'grant_once'",
                    "'purchase'",
                    "'admin_grant'",
                    "'admin_deduct'",
                    "'reservation'",
                    "'reservation_release'",
                    "'charge'",
                    "'refund'",
                    "'expire'",
                ]
            )
            + ")",
            name=op.f("ck_credit_entries_kind_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_credit_entries_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["subscriptions.id"],
            name=op.f("fk_credit_entries_subscription_id_subscriptions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["billing_transactions.id"],
            name=op.f("fk_credit_entries_transaction_id_billing_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_credit_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_entries")),
    )
    op.create_index(op.f("ix_credit_entries_job_id"), "credit_entries", ["job_id"], unique=False)
    op.create_index(
        "ix_credit_entries_user_id_created_at",
        "credit_entries",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_credit_entries_grant_period",
        "credit_entries",
        ["subscription_id", "period_start"],
        unique=True,
        postgresql_where="kind = 'grant_monthly'",
    )
    op.add_column("jobs", sa.Column("reserved_credits", sa.Integer(), nullable=True))
    op.add_column(
        "jobs", sa.Column("credits_settled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("plan_id", sa.Uuid(), nullable=True))
    op.add_column(
        "users", sa.Column("credits_monthly", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "users", sa.Column("credits_lasting", sa.Integer(), server_default="0", nullable=False)
    )
    op.create_foreign_key(
        op.f("fk_users_plan_id_plans"), "users", "plans", ["plan_id"], ["id"], ondelete="SET NULL"
    )
    _replace_reason_check(_NEW_REASONS)
    _seed()


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM voice_replacements WHERE reason = 'platform_key'")
    _replace_reason_check(_OLD_REASONS)
    op.drop_constraint(op.f("fk_users_plan_id_plans"), "users", type_="foreignkey")
    op.drop_column("users", "credits_lasting")
    op.drop_column("users", "credits_monthly")
    op.drop_column("users", "plan_id")
    op.drop_column("jobs", "credits_settled_at")
    op.drop_column("jobs", "reserved_credits")
    op.drop_index(
        "uq_credit_entries_grant_period",
        table_name="credit_entries",
        postgresql_where="kind = 'grant_monthly'",
    )
    op.drop_index("ix_credit_entries_user_id_created_at", table_name="credit_entries")
    op.drop_index(op.f("ix_credit_entries_job_id"), table_name="credit_entries")
    op.drop_table("credit_entries")
    op.drop_index(op.f("ix_billing_transactions_user_id"), table_name="billing_transactions")
    op.drop_table("billing_transactions")
    op.drop_index(op.f("ix_subscriptions_user_id"), table_name="subscriptions")
    op.drop_table("subscriptions")
    op.drop_table("billing_customers")
    op.drop_index(
        op.f("ix_billing_checkout_sessions_user_id"), table_name="billing_checkout_sessions"
    )
    op.drop_table("billing_checkout_sessions")
    op.drop_index(op.f("ix_plan_prices_plan_id"), table_name="plan_prices")
    op.drop_table("plan_prices")
    op.drop_table("plan_entitlements")
    op.drop_table("plans")
    op.drop_table("credit_packs")
    op.drop_table("billing_events")
