"""A clip's generated sound (M31)

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-18 22:00:00.000000

`ambience_operations` records each paid generation of a clip's sound (foley), one per
`generate_ambience` job, so a job never starts two. A job type and a cost kind. Only a
table is added and two checks widened.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0036"
down_revision: str | Sequence[str] | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice', 'make_camera_clip', 'import_clip', "
    "'render_short', 'write_publish_kit', 'generate_thumbnail', 'dub_project', "
    "'detect_character_regions', 'describe_character_photos', 'import_character_photo'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'generate_ambience'"
_OLD_COST_KINDS = "'text', 'image', 'tts', 'video', 'voice_design', 'music'"
_NEW_COST_KINDS = f"{_OLD_COST_KINDS}, 'ambience'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "ambience_operations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("clip_asset_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default="starting", nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("operation_name", sa.Text(), nullable=True),
        sa.Column("prompt_snapshot", sa.Text(), server_default="", nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('starting', 'running', 'succeeded', 'failed')",
            name=op.f("ck_ambience_operations_status_valid"),
        ),
        sa.CheckConstraint(
            "provider IN ('placeholder', 'runpod_foley')",
            name=op.f("ck_ambience_operations_provider_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["clip_asset_id"],
            ["video_clip_assets.id"],
            name=op.f("fk_ambience_operations_clip_asset_id_video_clip_assets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ambience_operations")),
        sa.UniqueConstraint("job_id", name=op.f("uq_ambience_operations_job_id")),
        sa.UniqueConstraint("operation_name", name=op.f("uq_ambience_operations_operation_name")),
    )
    op.create_index(
        op.f("ix_ambience_operations_clip_asset_id"), "ambience_operations", ["clip_asset_id"]
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")
    _replace_check("generation_costs", "kind_valid", f"kind IN ({_NEW_COST_KINDS})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM generation_costs WHERE kind = 'ambience'")
    _replace_check("generation_costs", "kind_valid", f"kind IN ({_OLD_COST_KINDS})")
    op.execute("DELETE FROM jobs WHERE job_type = 'generate_ambience'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_index(op.f("ix_ambience_operations_clip_asset_id"), table_name="ambience_operations")
    op.drop_table("ambience_operations")
