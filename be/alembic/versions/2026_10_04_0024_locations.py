"""Locations: places a series keeps coming back to, and the scenes set in them

Revision ID: 0024
Revises: 0023
Create Date: 2026-10-04 18:00:00.000000

A location has a name, an English description, and one reference image; an episode scene
may be set in one (`scenes.location_id`), whose image its image generation then sends.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "locations",
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_locations_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
        sa.UniqueConstraint(
            "series_id",
            "position",
            name="uq_locations_series_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index(op.f("ix_locations_series_id"), "locations", ["series_id"])
    op.add_column("scenes", sa.Column("location_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_scenes_location_id_locations"),
        "scenes",
        "locations",
        ["location_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(op.f("ix_scenes_location_id"), "scenes", ["location_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_scenes_location_id"), table_name="scenes")
    op.drop_constraint(op.f("fk_scenes_location_id_locations"), "scenes", type_="foreignkey")
    op.drop_column("scenes", "location_id")
    op.drop_index(op.f("ix_locations_series_id"), table_name="locations")
    op.drop_table("locations")
