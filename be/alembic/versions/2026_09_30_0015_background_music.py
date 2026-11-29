"""Background music: series music library, default tracks, episode music

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-01 09:00:00.000000

A series holds music tracks (uploaded or generated) and names its default intro, bed, and
outro tracks; episodes follow the series (`music_mode = series`), have none (`off`), or pick
their own (`custom`). Existing episodes follow their series, which has no tracks yet: they
sound as before. Renders record the music they were made with.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'import_music', 'generate_music'"
_OLD_COST_KINDS = "'text', 'image', 'tts', 'video', 'voice_design'"
_NEW_COST_KINDS = f"{_OLD_COST_KINDS}, 'music'"
_ROLES = ("intro", "bed", "outro")


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def _timestamps() -> list[sa.Column[sa.DateTime]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "music_tracks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("mime_type", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("prompt_snapshot", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("rights_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "role IN ('intro', 'bed', 'outro')", name=op.f("ck_music_tracks_role_valid")
        ),
        sa.CheckConstraint(
            "source IN ('upload', 'generated')", name=op.f("ck_music_tracks_source_valid")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'generating', 'pending_approval', 'approved', 'failed')",
            name=op.f("ck_music_tracks_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_music_tracks_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_music_tracks")),
    )
    op.create_index(op.f("ix_music_tracks_series_id"), "music_tracks", ["series_id"])

    for table in ("series", "projects"):
        for role in _ROLES:
            column = f"music_{role}_track_id"
            op.add_column(table, sa.Column(column, sa.Uuid(), nullable=True))
            op.create_foreign_key(
                op.f(f"fk_{table}_{column}_music_tracks"),
                table,
                "music_tracks",
                [column],
                ["id"],
                ondelete="SET NULL",
            )
    op.add_column(
        "series",
        sa.Column("has_music_intro_outro", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.add_column("projects", sa.Column("music_mode", sa.Text(), nullable=True))
    op.execute("UPDATE projects SET music_mode = 'series' WHERE format = 'cartoon'")
    op.create_check_constraint(
        op.f("ck_projects_music_mode_valid"),
        "projects",
        "music_mode IN ('series', 'off', 'custom')",
    )
    op.create_check_constraint(
        op.f("ck_projects_music_mode_by_format"),
        "projects",
        "(music_mode IS NOT NULL) = (format = 'cartoon')",
    )
    op.add_column(
        "render_assets",
        sa.Column(
            "music_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")
    _replace_check("generation_costs", "kind_valid", f"kind IN ({_NEW_COST_KINDS})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM generation_costs WHERE kind = 'music'")
    _replace_check("generation_costs", "kind_valid", f"kind IN ({_OLD_COST_KINDS})")
    op.execute("DELETE FROM jobs WHERE job_type IN ('import_music', 'generate_music')")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_column("render_assets", "music_snapshot")
    op.drop_constraint(op.f("ck_projects_music_mode_by_format"), "projects", type_="check")
    op.drop_constraint(op.f("ck_projects_music_mode_valid"), "projects", type_="check")
    op.drop_column("projects", "music_mode")
    op.drop_column("series", "has_music_intro_outro")
    for table in ("series", "projects"):
        for role in _ROLES:
            column = f"music_{role}_track_id"
            op.drop_constraint(op.f(f"fk_{table}_{column}_music_tracks"), table, type_="foreignkey")
            op.drop_column(table, column)
    op.drop_index(op.f("ix_music_tracks_series_id"), table_name="music_tracks")
    op.drop_table("music_tracks")
