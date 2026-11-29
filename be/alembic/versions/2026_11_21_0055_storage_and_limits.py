"""Per-user limits and storage usage (M38 D, M23)

Revision ID: 0055
Revises: 0054
Create Date: 2026-11-21 14:00:00.000000

`users.job_concurrency`, `users.video_concurrency`, `users.storage_quota_bytes` (null: the
server's defaults) and `user_storage_usage` (one row per user, counted by the storage
sweeper; a missing row is counted on first use). Only additions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0055"
down_revision: str | Sequence[str] | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("users", sa.Column("job_concurrency", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("video_concurrency", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("storage_quota_bytes", sa.BigInteger(), nullable=True))
    op.create_table(
        "user_storage_usage",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("is_stale", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_storage_usage_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_storage_usage")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("user_storage_usage")
    op.drop_column("users", "storage_quota_bytes")
    op.drop_column("users", "video_concurrency")
    op.drop_column("users", "job_concurrency")
