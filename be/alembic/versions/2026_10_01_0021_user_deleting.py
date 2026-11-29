"""Users: the `deleting` status (account deletion)

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-01 11:30:00.000000

A user who deleted their account keeps a `deleting` row only until their designed voices
are deleted on Google with their key; then every remaining row of theirs is removed.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0021"
down_revision: str | Sequence[str] | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_users_status_valid"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f(_NAME), "users", type_="check")
    op.create_check_constraint(op.f(_NAME), "users", "status IN ('active', 'disabled', 'deleting')")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("UPDATE users SET status = 'disabled' WHERE status = 'deleting'")
    op.drop_constraint(op.f(_NAME), "users", type_="check")
    op.create_check_constraint(op.f(_NAME), "users", "status IN ('active', 'disabled')")
