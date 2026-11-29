"""A narration cast member's look (M34b)

Revision ID: 0045
Revises: 0044
Create Date: 2026-11-20 09:00:00.000000

`project_characters.look`: `project_style` draws a library character's identity in the
project's style, `library` as its library views show it. Only a new column. Existing cast
members get `project_style` when their project has a style prompt (the default for new
ones), `library` otherwise; images already made stay as they are.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0045"
down_revision: str | Sequence[str] | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "project_characters",
        sa.Column("look", sa.Text(), server_default="library", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_project_characters_look_valid"),
        "project_characters",
        "look IN ('project_style', 'library')",
    )
    op.execute(
        "UPDATE project_characters SET look = 'project_style' FROM projects "
        "WHERE projects.id = project_characters.project_id "
        "AND btrim(coalesce(projects.style_prompt, '')) <> ''"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("ck_project_characters_look_valid"), "project_characters", type_="check"
    )
    op.drop_column("project_characters", "look")
