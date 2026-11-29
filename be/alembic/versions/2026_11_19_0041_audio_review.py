"""Audio review (M33)

Revision ID: 0041
Revises: 0040
Create Date: 2026-11-19 14:00:00.000000

Scene audio and line audio keep what their checks found (`review`: the voice's pitch
against the project's other approved speech, the transcript comparison, an automatic
redo); a job type for the transcript check. Only nullable columns are added and one
check widened.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0041"
down_revision: str | Sequence[str] | None = "0040"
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
    "'generate_ambience', 'review_scene_image'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'review_audio'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    for table in ("audio_assets", "line_audio_assets"):
        op.add_column(
            table, sa.Column("review", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
        )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'review_audio'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    for table in ("line_audio_assets", "audio_assets"):
        op.drop_column(table, "review")
