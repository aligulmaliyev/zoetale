"""Clip review (M33)

Revision ID: 0042
Revises: 0041
Create Date: 2026-11-19 16:00:00.000000

A clip version keeps what its check found (`review`: the frames looked at, and the issues
with the frame each is seen in); a job type for the check. Only a nullable column is added
and one check widened.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0042"
down_revision: str | Sequence[str] | None = "0041"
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
    "'generate_ambience', 'review_scene_image', 'review_audio'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'review_clip'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "video_clip_assets",
        sa.Column("review", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'review_clip'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_column("video_clip_assets", "review")
