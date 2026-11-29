"""Pronunciation lists (M36 C)

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-20 14:00:00.000000

`series.pronunciations` and `projects.pronunciations` (jsonb `[{"word", "say"}]`, default
`[]`): words respelled in the text sent to TTS. Only additions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0049"
down_revision: str | Sequence[str] | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    for table in ("series", "projects"):
        op.add_column(
            table,
            sa.Column(
                "pronunciations",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default="[]",
                nullable=False,
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in ("projects", "series"):
        op.drop_column(table, "pronunciations")
