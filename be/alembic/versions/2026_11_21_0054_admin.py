"""Admin panel: session scopes, access grants, audit log (M38 B)

Revision ID: 0054
Revises: 0053
Create Date: 2026-11-21 10:00:00.000000

`sessions.scope` (`app` / `admin`; every existing session is an app session),
`access_grants` (emails an admin let in), `admin_audit_log` (every admin action). Only
additions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0054"
down_revision: str | Sequence[str] | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column[sa.DateTime]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("sessions", sa.Column("scope", sa.Text(), server_default="app", nullable=False))
    op.create_check_constraint(
        op.f("ck_sessions_scope_valid"), "sessions", "scope IN ('app', 'admin')"
    )
    op.create_table(
        "access_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_access_grants_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_grants")),
        sa.UniqueConstraint("email", name="uq_access_grants_email"),
    )
    op.create_table(
        "admin_audit_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_admin_audit_log_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_audit_log")),
    )
    op.create_index(
        op.f("ix_admin_audit_log_actor_id"), "admin_audit_log", ["actor_id"], unique=False
    )
    op.create_index(
        "ix_admin_audit_log_created_at", "admin_audit_log", ["created_at"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_admin_audit_log_created_at", table_name="admin_audit_log")
    op.drop_index(op.f("ix_admin_audit_log_actor_id"), table_name="admin_audit_log")
    op.drop_table("admin_audit_log")
    op.drop_table("access_grants")
    # Admin sessions mean nothing to the code before M38: they end.
    op.execute("DELETE FROM sessions WHERE scope = 'admin'")
    op.drop_constraint(op.f("ck_sessions_scope_valid"), "sessions", type_="check")
    op.drop_column("sessions", "scope")
