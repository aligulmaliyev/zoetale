"""Recurring subjects of narration projects (M33)

Revision ID: 0039
Revises: 0038
Create Date: 2026-11-19 10:00:00.000000

A narration project keeps the people, animals, places, or objects that recur in its
scenes, each with one fixed description; a scene keeps which of them its image shows.
Two columns added with an empty default; nothing moved.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0039"
down_revision: str | Sequence[str] | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "projects",
        sa.Column(
            "recurring_subjects",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column(
        "scenes",
        sa.Column(
            "subject_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("scenes", "subject_ids")
    op.drop_column("projects", "recurring_subjects")
