"""Use the clean part of a clip (M37 C)

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-20 19:00:00.000000

A free job type, `trim_clip`: a new clip version cut from an earlier one before someone
walked in. Only one check widened.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0051"
down_revision: str | Sequence[str] | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice', 'make_camera_clip', 'import_clip', "
    "'render_short', 'write_publish_kit', 'generate_thumbnail', 'dub_project', "
    "'detect_character_regions', 'describe_character_photos', 'import_character_photo', "
    "'generate_ambience', 'review_scene_image', 'review_audio', 'review_clip', "
    "'describe_character_design'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'trim_clip'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'trim_clip'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
