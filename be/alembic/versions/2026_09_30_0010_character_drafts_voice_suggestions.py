"""jobs.result, voice_suggestions, and the draft_character / suggest_voices job types

Revision ID: 0010
Revises: 0009
Create Date: 2026-09-30 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'draft_character', 'suggest_voices'"


def _replace_job_type_check(allowed_values: str) -> None:
    name = op.f("ck_jobs_job_type_valid")
    op.drop_constraint(name, "jobs", type_="check")
    op.create_check_constraint(name, "jobs", f"job_type IN ({allowed_values})")


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("jobs", sa.Column("result", postgresql.JSONB(), nullable=True))
    _replace_job_type_check(_NEW_JOB_TYPES)
    op.create_table(
        "voice_suggestions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("voice_name", sa.Text(), nullable=False),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("sample_text", sa.Text(), nullable=False),
        sa.Column("sample_path", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('open', 'used', 'discarded')",
            name=op.f("ck_voice_suggestions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_voice_suggestions_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voice_suggestions")),
    )
    op.create_index(
        "ix_voice_suggestions_character_id_status",
        "voice_suggestions",
        ["character_id", "status"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_voice_suggestions_character_id_status", table_name="voice_suggestions")
    op.drop_table("voice_suggestions")
    op.execute("DELETE FROM jobs WHERE job_type IN ('draft_character', 'suggest_voices')")
    _replace_job_type_check(_OLD_JOB_TYPES)
    op.drop_column("jobs", "result")
