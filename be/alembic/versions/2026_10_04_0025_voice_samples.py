"""Voice samples: an account job that speaks a prebuilt voice's sample

Revision ID: 0025
Revises: 0024
Create Date: 2026-10-04 18:00:00.000000

A `sample_voice` job speaks a fixed sentence with one prebuilt voice so the user can hear it
before choosing; it belongs to its owner only (no project, no series), so a job may now have
neither.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'sample_voice'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")
    _replace_check("jobs", "one_owner", "num_nonnulls(project_id, series_id) <= 1")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'sample_voice'")
    _replace_check("jobs", "one_owner", "num_nonnulls(project_id, series_id) = 1")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
