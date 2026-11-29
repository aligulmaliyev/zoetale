"""Quality mode and image candidates (M33)

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-19 14:10:40.754900

A series keeps `quality_mode` (off by default) and `image_candidates` (1 by default); a
narration project keeps its own (filled here as off and 1), an episode none (it reads its
series'). Only columns and checks added; every existing row behaves as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0040"
down_revision: str | Sequence[str] | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "series", sa.Column("quality_mode", sa.Text(), server_default="off", nullable=False)
    )
    op.add_column(
        "series",
        sa.Column("image_candidates", sa.SmallInteger(), server_default="1", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_series_quality_mode_valid"), "series", "quality_mode IN ('off', 'on')"
    )
    op.create_check_constraint(
        op.f("ck_series_image_candidates_range"), "series", "image_candidates IN (1, 2)"
    )
    op.add_column("projects", sa.Column("quality_mode", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("image_candidates", sa.SmallInteger(), nullable=True))
    op.execute(
        "UPDATE projects SET quality_mode = 'off', image_candidates = 1 WHERE format = 'narration'"
    )
    op.create_check_constraint(
        op.f("ck_projects_quality_mode_valid"), "projects", "quality_mode IN ('off', 'on')"
    )
    op.create_check_constraint(
        op.f("ck_projects_quality_by_format"),
        "projects",
        "(format = 'narration' AND quality_mode IS NOT NULL AND image_candidates IN (1, 2)) "
        "OR (format = 'cartoon' AND quality_mode IS NULL AND image_candidates IS NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_projects_quality_by_format"), "projects", type_="check")
    op.drop_constraint(op.f("ck_projects_quality_mode_valid"), "projects", type_="check")
    op.drop_column("projects", "image_candidates")
    op.drop_column("projects", "quality_mode")
    op.drop_constraint(op.f("ck_series_image_candidates_range"), "series", type_="check")
    op.drop_constraint(op.f("ck_series_quality_mode_valid"), "series", type_="check")
    op.drop_column("series", "image_candidates")
    op.drop_column("series", "quality_mode")
