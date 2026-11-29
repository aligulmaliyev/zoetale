"""Budget mode: a scene's clip can be a free camera move over its still

Revision ID: 0026
Revises: 0025
Create Date: 2026-10-04 20:00:00.000000

`scenes.clip_source` (`ai` / `camera`) chooses how the scene's next clip is made; a camera
clip is drawn from the approved image with ffmpeg by a `make_camera_clip` job (free), and its
clip version names the `camera` provider.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0026"
down_revision: str | Sequence[str] | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'make_camera_clip'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "scenes", sa.Column("clip_source", sa.Text(), server_default="ai", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_scenes_clip_source_valid"), "scenes", "clip_source IN ('ai', 'camera')"
    )
    _replace_check(
        "video_clip_assets", "provider_valid", "provider IN ('gemini', 'placeholder', 'camera')"
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'make_camera_clip'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.execute("DELETE FROM video_clip_assets WHERE provider = 'camera'")
    _replace_check("video_clip_assets", "provider_valid", "provider IN ('gemini', 'placeholder')")
    op.drop_constraint(op.f("ck_scenes_clip_source_valid"), "scenes", type_="check")
    op.drop_column("scenes", "clip_source")
