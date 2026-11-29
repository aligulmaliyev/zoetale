"""Own media: a scene's clip can be a video the user uploaded

Revision ID: 0027
Revises: 0026
Create Date: 2026-10-04 22:00:00.000000

An uploaded video becomes a clip version of the `upload` provider; a free `import_clip` job
checks it with ffprobe and converts it (video at the clip size, its sound as the ambience).
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0027"
down_revision: str | Sequence[str] | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice', 'make_camera_clip'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'import_clip'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    _replace_check(
        "video_clip_assets",
        "provider_valid",
        "provider IN ('gemini', 'placeholder', 'camera', 'upload')",
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'import_clip'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.execute("DELETE FROM video_clip_assets WHERE provider = 'upload'")
    _replace_check(
        "video_clip_assets", "provider_valid", "provider IN ('gemini', 'placeholder', 'camera')"
    )
