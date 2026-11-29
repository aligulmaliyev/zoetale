"""Export: render subtitles, compilations, compilation renders, export job types

Revision ID: 0013
Revises: 0012
Create Date: 2026-09-30 23:00:00.000000

`render_assets.subtitle_path` keeps a render's merged SRT (null for older renders: the series
ZIP rebuilds theirs). Compilations join completed episodes of a series, in order, into one
versioned, approvable video.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'export_series_zip', 'render_compilation'"


def _replace_job_types(job_types: str) -> None:
    constraint = op.f("ck_jobs_job_type_valid")
    op.drop_constraint(constraint, "jobs", type_="check")
    op.create_check_constraint(constraint, "jobs", f"job_type IN ({job_types})")


def _timestamps() -> list[sa.Column[sa.DateTime]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("render_assets", sa.Column("subtitle_path", sa.Text(), nullable=True))
    _replace_job_types(_NEW_JOB_TYPES)

    op.create_table(
        "compilations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("has_title_cards", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("title_card_seconds", sa.Integer(), server_default="3", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_compilations_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compilations")),
    )
    op.create_index(op.f("ix_compilations_series_id"), "compilations", ["series_id"])

    op.create_table(
        "compilation_episodes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("compilation_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["compilation_id"],
            ["compilations.id"],
            name=op.f("fk_compilation_episodes_compilation_id_compilations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_compilation_episodes_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compilation_episodes")),
        sa.UniqueConstraint(
            "compilation_id",
            "project_id",
            name="uq_compilation_episodes_compilation_id_project_id",
        ),
        sa.UniqueConstraint(
            "compilation_id",
            "position",
            name="uq_compilation_episodes_compilation_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index(
        op.f("ix_compilation_episodes_project_id"), "compilation_episodes", ["project_id"]
    )

    op.create_table(
        "compilation_render_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("compilation_id", sa.Uuid(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "render_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'generating', 'pending_approval', 'approved', 'failed')",
            name=op.f("ck_compilation_render_assets_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["compilation_id"],
            ["compilations.id"],
            name=op.f("fk_compilation_render_assets_compilation_id_compilations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compilation_render_assets")),
        sa.UniqueConstraint(
            "compilation_id",
            "version",
            name="uq_compilation_render_assets_compilation_id_version",
        ),
    )
    op.create_index(
        "uq_compilation_render_assets_compilation_id_current",
        "compilation_render_assets",
        ["compilation_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_compilation_render_assets_compilation_id_current",
        table_name="compilation_render_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("compilation_render_assets")
    op.drop_index(op.f("ix_compilation_episodes_project_id"), table_name="compilation_episodes")
    op.drop_table("compilation_episodes")
    op.drop_index(op.f("ix_compilations_series_id"), table_name="compilations")
    op.drop_table("compilations")
    op.execute("DELETE FROM jobs WHERE job_type IN ('export_series_zip', 'render_compilation')")
    _replace_job_types(_OLD_JOB_TYPES)
    op.drop_column("render_assets", "subtitle_path")
