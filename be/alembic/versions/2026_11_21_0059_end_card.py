"""The Zoetale end card (M45)

Revision ID: 0059
Revises: 0058
Create Date: 2026-11-21 09:00:00.000000

`has_end_card` on renders, compilation renders, and shorts: whether the Zoetale end card
follows the video, decided from the owner's plan when the work was queued. Existing rows
have none. Only additions; the downgrade drops the columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0059"
down_revision: str | Sequence[str] | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("render_assets", "compilation_render_assets", "shorts")


def upgrade() -> None:
    """Upgrade schema."""
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("has_end_card", sa.Boolean(), server_default="false", nullable=False),
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_TABLES):
        op.drop_column(table, "has_end_card")
