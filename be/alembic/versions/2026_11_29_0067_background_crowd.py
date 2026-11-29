"""Background crowd on scenes (release 1.9)

Revision ID: 0067
Revises: 0066
Create Date: 2026-11-29 12:00:00.000000

- `scenes.has_background_crowd`: the image may show a crowd far behind the main subjects
  (a stadium); false keeps everyone else out of the picture, as before.

Only an addition; the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0067"
down_revision: str | Sequence[str] | None = "0066"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "scenes",
        sa.Column("has_background_crowd", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("scenes", "has_background_crowd")
