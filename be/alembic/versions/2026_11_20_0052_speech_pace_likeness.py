"""Speech pace and photo likeness (M37 E)

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-20 20:00:00.000000

`speech_pace` (slow / normal / fast, default normal) on projects, series, and characters;
`characters.likeness` (stylised / realistic_3d / photoreal, null = realistic 3D for a
character made from photos). Only columns and checks added; every existing row speaks and
draws as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0052"
down_revision: str | Sequence[str] | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("projects", "series", "characters")


def upgrade() -> None:
    """Upgrade schema."""
    for table in _TABLES:
        op.add_column(
            table, sa.Column("speech_pace", sa.Text(), server_default="normal", nullable=False)
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_speech_pace_valid"),
            table,
            "speech_pace IN ('slow', 'normal', 'fast')",
        )
    op.add_column("characters", sa.Column("likeness", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_characters_likeness_valid"),
        "characters",
        "likeness IN ('stylised', 'realistic_3d', 'photoreal')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_characters_likeness_valid"), "characters", type_="check")
    op.drop_column("characters", "likeness")
    for table in reversed(_TABLES):
        op.drop_constraint(op.f(f"ck_{table}_speech_pace_valid"), table, type_="check")
        op.drop_column(table, "speech_pace")
