"""designed_voices (Voice Design candidates and cleanup) and the design_voice job type

Revision ID: 0008
Revises: 0007
Create Date: 2026-09-30 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'design_voice'"


def _replace_job_type_check(allowed_values: str) -> None:
    name = op.f("ck_jobs_job_type_valid")
    op.drop_constraint(name, "jobs", type_="check")
    op.create_check_constraint(name, "jobs", f"job_type IN ({allowed_values})")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "designed_voices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("voice_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="candidate", nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=True),
        sa.Column("character_id", sa.Uuid(), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("sample_path", sa.Text(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delete_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_delete_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('candidate', 'in_use', 'released', 'deleted')",
            name=op.f("ck_designed_voices_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_designed_voices_character_id_characters"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_designed_voices_series_id_series"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_designed_voices")),
        sa.UniqueConstraint("voice_id", name=op.f("uq_designed_voices_voice_id")),
        sa.UniqueConstraint("job_id", name=op.f("uq_designed_voices_job_id")),
    )
    op.create_index(op.f("ix_designed_voices_character_id"), "designed_voices", ["character_id"])
    op.create_index(op.f("ix_designed_voices_series_id"), "designed_voices", ["series_id"])
    op.create_index(
        "ix_designed_voices_status_released_at", "designed_voices", ["status", "released_at"]
    )
    _replace_job_type_check(_NEW_JOB_TYPES)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'design_voice'")
    _replace_job_type_check(_OLD_JOB_TYPES)
    op.drop_index("ix_designed_voices_status_released_at", table_name="designed_voices")
    op.drop_index(op.f("ix_designed_voices_series_id"), table_name="designed_voices")
    op.drop_index(op.f("ix_designed_voices_character_id"), table_name="designed_voices")
    op.drop_table("designed_voices")
