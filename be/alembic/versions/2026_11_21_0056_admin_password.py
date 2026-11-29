"""Admin sign-in with a password and an authenticator code (M40 A)

Revision ID: 0056
Revises: 0055
Create Date: 2026-11-21 18:00:00.000000

On `users`: the scrypt password hash and when it was set, failed attempts and the lockout,
and the TOTP secret sealed with the envelope encryption (ciphertext, nonce, wrapped key,
master key id), when it was turned on, and the last accepted step. `admin_sign_in_attempts`
counts sign-in attempts per hashed client address. Only additions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0056"
down_revision: str | Sequence[str] | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USER_COLUMNS = [
    sa.Column("password_hash", sa.Text(), nullable=True),
    sa.Column("password_set_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("failed_login_count", sa.Integer(), server_default="0", nullable=False),
    sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    sa.Column("totp_secret_ciphertext", sa.LargeBinary(), nullable=True),
    sa.Column("totp_nonce", sa.LargeBinary(), nullable=True),
    sa.Column("totp_wrapped_key", sa.LargeBinary(), nullable=True),
    sa.Column("totp_master_key_id", sa.Text(), nullable=True),
    sa.Column("totp_enabled_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("totp_last_step", sa.BigInteger(), nullable=True),
]


def upgrade() -> None:
    """Upgrade schema."""
    for column in _USER_COLUMNS:
        op.add_column("users", column)
    op.create_table(
        "admin_sign_in_attempts",
        sa.Column("ip_hash", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_sign_in_attempts")),
    )
    op.create_index(
        "ix_admin_sign_in_attempts_ip_hash_created_at",
        "admin_sign_in_attempts",
        ["ip_hash", "created_at"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_admin_sign_in_attempts_ip_hash_created_at", table_name="admin_sign_in_attempts"
    )
    op.drop_table("admin_sign_in_attempts")
    for column in reversed(_USER_COLUMNS):
        op.drop_column("users", column.name)
