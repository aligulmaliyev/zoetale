"""Accounts: an owner is always given explicitly

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-01 15:00:00.000000

The first admin was the default owner while the code did not yet know its users; every
row is now created with its user, so the default goes: a row without an owner fails.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FIRST_ADMIN_ID = "00000000-0000-4000-8000-000000000001"
_OWNED_TABLES = (
    "series",
    "projects",
    "jobs",
    "generation_costs",
    "designed_voices",
    "voice_replacements",
)


def upgrade() -> None:
    """Upgrade schema."""
    for table in _OWNED_TABLES:
        op.alter_column(table, "owner_id", server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    for table in _OWNED_TABLES:
        op.alter_column(table, "owner_id", server_default=f"{FIRST_ADMIN_ID}")
