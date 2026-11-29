"""Narration music: a narration project's own music library and picks

Revision ID: 0023
Revises: 0022
Create Date: 2026-10-04 14:00:00.000000

A music track belongs to a series or to a narration project (`music_tracks.project_id`).
A narration project's `music_mode` is null or `off` (no music) or `custom` (its own picks).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_MUSIC_MODE = "(music_mode IS NOT NULL) = (format = 'cartoon')"
_NEW_MUSIC_MODE = (
    "(format = 'cartoon' AND music_mode IS NOT NULL) OR (format = 'narration' AND "
    "(music_mode IS NULL OR music_mode IN ('off', 'custom')))"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("music_tracks", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_music_tracks_project_id_projects"),
        "music_tracks",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_music_tracks_project_id"), "music_tracks", ["project_id"])
    op.alter_column("music_tracks", "series_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_music_tracks_one_owner"),
        "music_tracks",
        "(series_id IS NULL) <> (project_id IS NULL)",
    )
    op.drop_constraint(op.f("ck_projects_music_mode_by_format"), "projects", type_="check")
    op.create_check_constraint(
        op.f("ck_projects_music_mode_by_format"), "projects", _NEW_MUSIC_MODE
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE projects SET music_mode = NULL, music_intro_track_id = NULL, "
        "music_bed_track_id = NULL, music_outro_track_id = NULL WHERE format = 'narration'"
    )
    op.drop_constraint(op.f("ck_projects_music_mode_by_format"), "projects", type_="check")
    op.create_check_constraint(
        op.f("ck_projects_music_mode_by_format"), "projects", _OLD_MUSIC_MODE
    )
    op.execute("DELETE FROM music_tracks WHERE project_id IS NOT NULL")
    op.drop_constraint(op.f("ck_music_tracks_one_owner"), "music_tracks", type_="check")
    op.alter_column("music_tracks", "series_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index(op.f("ix_music_tracks_project_id"), table_name="music_tracks")
    op.drop_constraint(
        op.f("fk_music_tracks_project_id_projects"), "music_tracks", type_="foreignkey"
    )
    op.drop_column("music_tracks", "project_id")
