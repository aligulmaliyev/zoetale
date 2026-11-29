"""The admin panel runs the business (M43)

Revision ID: 0058
Revises: 0057
Create Date: 2026-11-21 05:10:42.363280

Coupons (and a checkout's coupon and discounted amount), archived plans, partial refunds
(`billing_transactions.refunded_usd`, `refund_requested_at`, the status
`partially_refunded`), feature flags, engine kill switches, announcements, platform settings
(maintenance, spend alerts), invite codes, admins' notes, users' tags and entitlement
overrides, sign-in history (no IP address), provider throttles, worker heartbeats, and the
waitlist's sources. Only additions; the downgrade removes them (a partially refunded
transaction becomes completed again).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0058"
down_revision: str | Sequence[str] | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "announcements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("text", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audience", sa.Text(), server_default="all", nullable=False),
        sa.Column("audience_value", sa.Text(), server_default="", nullable=False),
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
            "audience IN ('all', 'plan', 'tag')", name=op.f("ck_announcements_audience_valid")
        ),
        sa.CheckConstraint(
            "level IN ('info', 'warning', 'maintenance')", name=op.f("ck_announcements_level_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_announcements")),
    )
    op.create_table(
        "coupons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("percent_off", sa.Integer(), nullable=True),
        sa.Column("amount_off_usd", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "plan_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("applies_to_packs", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("uses", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "provider_discount_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coupons")),
        sa.UniqueConstraint("code", name="uq_coupons_code"),
    )
    op.create_table(
        "feature_flags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "plan_overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "user_overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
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
            "key IN ('platform_engines', 'lip_sync', 'elevenlabs', 'music_generation', "
            "'shorts', 'dubbing', 'publish_kit', 'apple_sign_in', 'email_sign_in', "
            "'open_signups')",
            name=op.f("ck_feature_flags_key_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feature_flags")),
        sa.UniqueConstraint("key", name="uq_feature_flags_key"),
    )
    op.create_table(
        "platform_settings",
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
        sa.PrimaryKeyConstraint("key", name=op.f("pk_platform_settings")),
    )
    op.create_table(
        "provider_throttles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_throttles")),
    )
    op.create_index(
        "ix_provider_throttles_created_at", "provider_throttles", ["created_at"], unique=False
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("hostname", sa.Text(), server_default="", nullable=False),
        sa.Column("running_jobs", sa.Integer(), server_default="0", nullable=False),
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
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )
    op.create_table(
        "admin_user_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_admin_user_notes_author_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_admin_user_notes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_user_notes")),
    )
    op.create_index(
        op.f("ix_admin_user_notes_user_id"), "admin_user_notes", ["user_id"], unique=False
    )
    op.create_table(
        "engine_switches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=True),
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
            "engine IN ('gemini', 'elevenlabs', 'runpod')",
            name=op.f("ck_engine_switches_engine_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["users.id"],
            name=op.f("fk_engine_switches_changed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_engine_switches")),
        sa.UniqueConstraint("engine", name="uq_engine_switches_engine"),
    )
    op.create_table(
        "invite_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("used_by", sa.Uuid(), nullable=True),
        sa.Column("used_email", sa.Text(), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_invite_codes_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["used_by"],
            ["users.id"],
            name=op.f("fk_invite_codes_used_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invite_codes")),
        sa.UniqueConstraint("code", name="uq_invite_codes_code"),
    )
    op.create_table(
        "sign_in_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), server_default="", nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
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
        sa.CheckConstraint("scope IN ('app', 'admin')", name=op.f("ck_sign_in_events_scope_valid")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_sign_in_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sign_in_events")),
    )
    op.create_index(
        "ix_sign_in_events_user_id_created_at",
        "sign_in_events",
        ["user_id", "created_at"],
        unique=False,
    )
    op.add_column("billing_checkout_sessions", sa.Column("coupon_id", sa.Uuid(), nullable=True))
    op.add_column(
        "billing_checkout_sessions",
        sa.Column("amount_usd", sa.Numeric(precision=10, scale=2), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_billing_checkout_sessions_coupon_id_coupons"),
        "billing_checkout_sessions",
        "coupons",
        ["coupon_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "billing_transactions",
        sa.Column(
            "refunded_usd", sa.Numeric(precision=10, scale=2), server_default="0", nullable=False
        ),
    )
    op.add_column(
        "billing_transactions",
        sa.Column("refund_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("plans", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "tags", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "entitlement_overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column(
        "waitlist_requests",
        sa.Column(
            "source", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )
    op.drop_constraint(
        op.f("ck_billing_transactions_status_valid"), "billing_transactions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_billing_transactions_status_valid"),
        "billing_transactions",
        "status IN ('completed', 'failed', 'refunded', 'partially_refunded')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE billing_transactions SET status = 'completed' WHERE status = 'partially_refunded'"
    )
    op.drop_constraint(
        op.f("ck_billing_transactions_status_valid"), "billing_transactions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_billing_transactions_status_valid"),
        "billing_transactions",
        "status IN ('completed', 'failed', 'refunded')",
    )
    op.drop_column("waitlist_requests", "source")
    op.drop_column("users", "entitlement_overrides")
    op.drop_column("users", "tags")
    op.drop_column("plans", "archived_at")
    op.drop_column("billing_transactions", "refund_requested_at")
    op.drop_column("billing_transactions", "refunded_usd")
    op.drop_constraint(
        op.f("fk_billing_checkout_sessions_coupon_id_coupons"),
        "billing_checkout_sessions",
        type_="foreignkey",
    )
    op.drop_column("billing_checkout_sessions", "amount_usd")
    op.drop_column("billing_checkout_sessions", "coupon_id")
    op.drop_index("ix_sign_in_events_user_id_created_at", table_name="sign_in_events")
    op.drop_table("sign_in_events")
    op.drop_table("invite_codes")
    op.drop_table("engine_switches")
    op.drop_index(op.f("ix_admin_user_notes_user_id"), table_name="admin_user_notes")
    op.drop_table("admin_user_notes")
    op.drop_table("worker_heartbeats")
    op.drop_index("ix_provider_throttles_created_at", table_name="provider_throttles")
    op.drop_table("provider_throttles")
    op.drop_table("platform_settings")
    op.drop_table("feature_flags")
    op.drop_table("coupons")
    op.drop_table("announcements")
