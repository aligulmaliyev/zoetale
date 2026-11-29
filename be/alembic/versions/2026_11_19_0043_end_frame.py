"""End frame (M33)

Revision ID: 0043
Revises: 0042
Create Date: 2026-11-19 18:00:00.000000

A scene may end its AI clip on an end-frame image (`end_frame`, off by default, and its
`end_state` sentence). End frames are image versions of their scene (`image_assets.kind`,
`scene` for every existing row): the one-current index is widened to one current version per
scene and kind, so every existing row stays valid. The downgrade deletes the end frames.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0043"
down_revision: str | Sequence[str] | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("scenes", sa.Column("end_frame", sa.Text(), server_default="off", nullable=False))
    op.add_column("scenes", sa.Column("end_state", sa.Text(), server_default="", nullable=False))
    op.create_check_constraint(
        op.f("ck_scenes_end_frame_valid"), "scenes", "end_frame IN ('off', 'on')"
    )
    op.add_column(
        "image_assets", sa.Column("kind", sa.Text(), server_default="scene", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_image_assets_kind_valid"), "image_assets", "kind IN ('scene', 'end_frame')"
    )
    op.drop_index("uq_image_assets_scene_id_current", table_name="image_assets")
    op.create_index(
        "uq_image_assets_scene_id_kind_current",
        "image_assets",
        ["scene_id", "kind"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM image_assets WHERE kind = 'end_frame'")
    op.drop_index(
        "uq_image_assets_scene_id_kind_current",
        table_name="image_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "uq_image_assets_scene_id_current",
        "image_assets",
        ["scene_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.drop_constraint(op.f("ck_image_assets_kind_valid"), "image_assets", type_="check")
    op.drop_column("image_assets", "kind")
    op.drop_constraint(op.f("ck_scenes_end_frame_valid"), "scenes", type_="check")
    op.drop_column("scenes", "end_state")
    op.drop_column("scenes", "end_frame")
