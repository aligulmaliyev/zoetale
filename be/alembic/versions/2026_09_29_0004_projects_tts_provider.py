"""projects.tts_provider and projects.narration_style

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-29 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing projects were voiced with edge-tts; the server default only backfills them.
    op.add_column(
        "projects",
        sa.Column("tts_provider", sa.Text(), server_default="edge", nullable=False),
    )
    op.alter_column("projects", "tts_provider", server_default=None)
    op.create_check_constraint(
        op.f("ck_projects_tts_provider_valid"),
        "projects",
        "tts_provider IN ('edge', 'gemini')",
    )
    op.add_column(
        "projects",
        sa.Column("narration_style", sa.Text(), server_default="", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("projects", "narration_style")
    op.drop_constraint(op.f("ck_projects_tts_provider_valid"), "projects", type_="check")
    op.drop_column("projects", "tts_provider")
