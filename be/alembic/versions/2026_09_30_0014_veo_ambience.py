"""Veo ambience: clips keep their generated sound, per-scene keep / drop

Revision ID: 0014
Revises: 0013
Create Date: 2026-09-30 23:30:00.000000

`video_clip_assets.ambience_path` holds the sound Veo generated with a clip (null for older
clips until "Restore ambience"). Scenes may override their project's (series') default
`ambient_mode`: series default `keep`, narration projects `drop` (they sound as before).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MODES = "'keep', 'drop'"
_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'restore_ambience'"
_OLD_NARRATION_ONLY = (
    "language",
    "voice_name",
    "tts_provider",
    "narration_style",
    "aspect_ratio",
    "style_prompt",
    "video_model_tier",
    "video_resolution",
    "mouth_motion",
    "target_duration_seconds",
)
_NEW_NARRATION_ONLY = (*_OLD_NARRATION_ONLY[:-1], "ambient_mode", "target_duration_seconds")


def _settings_by_format(columns: Sequence[str]) -> str:
    return (
        "(format = 'narration' AND "
        + " AND ".join(f"{name} IS NOT NULL" for name in columns)
        + " AND is_subtitles_enabled IS NULL) OR (format = 'cartoon' AND "
        + " AND ".join(f"{name} IS NULL" for name in columns if name != "target_duration_seconds")
        + ")"
    )


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("video_clip_assets", sa.Column("ambience_path", sa.Text(), nullable=True))

    op.add_column("scenes", sa.Column("ambient_mode", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_scenes_ambient_mode_valid"), "scenes", f"ambient_mode IN ({_MODES})"
    )

    op.add_column(
        "series", sa.Column("ambient_mode", sa.Text(), server_default="keep", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_series_ambient_mode_valid"), "series", f"ambient_mode IN ({_MODES})"
    )

    op.add_column("projects", sa.Column("ambient_mode", sa.Text(), nullable=True))
    op.execute("UPDATE projects SET ambient_mode = 'drop' WHERE format = 'narration'")
    op.create_check_constraint(
        op.f("ck_projects_ambient_mode_valid"), "projects", f"ambient_mode IN ({_MODES})"
    )
    _replace_check("projects", "settings_by_format", _settings_by_format(_NEW_NARRATION_ONLY))
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'restore_ambience'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    _replace_check("projects", "settings_by_format", _settings_by_format(_OLD_NARRATION_ONLY))
    op.drop_constraint(op.f("ck_projects_ambient_mode_valid"), "projects", type_="check")
    op.drop_column("projects", "ambient_mode")
    op.drop_constraint(op.f("ck_series_ambient_mode_valid"), "series", type_="check")
    op.drop_column("series", "ambient_mode")
    op.drop_constraint(op.f("ck_scenes_ambient_mode_valid"), "scenes", type_="check")
    op.drop_column("scenes", "ambient_mode")
    op.drop_column("video_clip_assets", "ambience_path")
