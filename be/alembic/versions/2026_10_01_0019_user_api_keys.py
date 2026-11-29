"""Bring your own key: users' encrypted Gemini keys; voices and operations bound to a key

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-01 09:25:58.755239

`user_api_keys` holds each user's key envelope-encrypted (never the plaintext; the last four
characters for display), at most one `active` per user. Designed voices and Veo operations
record the key that made them (`api_key_id`), since they live in that key's Google project.
Existing rows keep null: they were made with the server's development key.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "user_api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), server_default="gemini", nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("wrapped_data_key", sa.LargeBinary(), nullable=False),
        sa.Column("master_key_id", sa.Text(), nullable=False),
        sa.Column("last4", sa.Text(), nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("provider IN ('gemini')", name=op.f("ck_user_api_keys_provider_valid")),
        sa.CheckConstraint(
            "status IN ('active', 'retiring')", name=op.f("ck_user_api_keys_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_api_keys_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_api_keys")),
    )
    op.create_index(op.f("ix_user_api_keys_user_id"), "user_api_keys", ["user_id"], unique=False)
    op.create_index(
        "uq_user_api_keys_one_active",
        "user_api_keys",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.add_column("designed_voices", sa.Column("api_key_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_designed_voices_api_key_id"), "designed_voices", ["api_key_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_designed_voices_api_key_id_user_api_keys"),
        "designed_voices",
        "user_api_keys",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("video_operations", sa.Column("api_key_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_video_operations_api_key_id"), "video_operations", ["api_key_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_video_operations_api_key_id_user_api_keys"),
        "video_operations",
        "user_api_keys",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_video_operations_api_key_id_user_api_keys"), "video_operations", type_="foreignkey"
    )
    op.drop_index(op.f("ix_video_operations_api_key_id"), table_name="video_operations")
    op.drop_column("video_operations", "api_key_id")
    op.drop_constraint(
        op.f("fk_designed_voices_api_key_id_user_api_keys"), "designed_voices", type_="foreignkey"
    )
    op.drop_index(op.f("ix_designed_voices_api_key_id"), table_name="designed_voices")
    op.drop_column("designed_voices", "api_key_id")
    op.drop_index(
        "uq_user_api_keys_one_active",
        table_name="user_api_keys",
        postgresql_where=sa.text("status = 'active'"),
    )
    op.drop_index(op.f("ix_user_api_keys_user_id"), table_name="user_api_keys")
    op.drop_table("user_api_keys")
