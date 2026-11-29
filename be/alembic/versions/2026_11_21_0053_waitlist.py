"""Waitlist requests (M38 E)

Revision ID: 0053
Revises: 0052
Create Date: 2026-11-21 09:00:00.000000

`waitlist_requests`: requests for access sent from the landing page (closed beta). Only a
new table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0053"
down_revision: str | Sequence[str] | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "waitlist_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("wants", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), server_default="", nullable=False),
        sa.Column("locale", sa.Text(), server_default="en", nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("ip_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'dismissed')",
            name=op.f("ck_waitlist_requests_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_waitlist_requests")),
    )
    op.create_index(
        op.f("ix_waitlist_requests_email"), "waitlist_requests", ["email"], unique=False
    )
    op.create_index(
        "ix_waitlist_requests_ip_hash_created_at",
        "waitlist_requests",
        ["ip_hash", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_waitlist_requests_ip_hash_created_at", table_name="waitlist_requests")
    op.drop_index(op.f("ix_waitlist_requests_email"), table_name="waitlist_requests")
    op.drop_table("waitlist_requests")
