"""Kit text on narration projects (release 1.9)

Revision ID: 0068
Revises: 0067
Create Date: 2026-11-29 13:00:00.000000

- `projects.allow_kit_text`: a narration project's images may show numbers and names
  printed on clothing (a football kit); false keeps every image free of text, as before.
  Episodes keep false.

Only an addition; the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0068"
down_revision: str | Sequence[str] | None = "0067"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "projects",
        sa.Column("allow_kit_text", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("projects", "allow_kit_text")
