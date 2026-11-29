"""Social formats: word-by-word captions, scene timeline on renders, vertical shorts

Revision ID: 0028
Revises: 0027
Create Date: 2026-10-05 00:00:00.000000

A render records where each scene sits (`render_assets.scene_timeline`); a `render_short`
job cuts chosen scenes of the render into a vertical `shorts` row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0028"
down_revision: str | Sequence[str] | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice', 'make_camera_clip', 'import_clip'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'render_short'"
_STATUSES = "'draft', 'generating', 'pending_approval', 'approved', 'failed'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "render_assets",
        sa.Column("scene_timeline", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_table(
        "shorts",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("render_id", sa.Uuid(), nullable=True),
        sa.Column(
            "scene_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("framing", sa.Text(), nullable=False),
        sa.Column("has_captions", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"status IN ({_STATUSES})", name=op.f("ck_shorts_status_valid")),
        sa.CheckConstraint("framing IN ('blur', 'crop')", name=op.f("ck_shorts_framing_valid")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_shorts_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["render_id"],
            ["render_assets.id"],
            name=op.f("fk_shorts_render_id_render_assets"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shorts")),
    )
    op.create_index(op.f("ix_shorts_project_id"), "shorts", ["project_id"], unique=False)
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM jobs WHERE job_type = 'render_short'")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_index(op.f("ix_shorts_project_id"), table_name="shorts")
    op.drop_table("shorts")
    op.drop_column("render_assets", "scene_timeline")
