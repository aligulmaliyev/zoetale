"""Animation stage: video settings, motion prompts, clips, video operations, the cost ledger

Revision ID: 0011
Revises: 0010
Create Date: 2026-09-30 18:00:00.000000

Narration projects get their own video settings (Lite, 720p, mouths closed); series get
Lite, 720p, mouths talking, and no spending limit. Projects at stage `render` have no clips
yet: they move back to `animation` and their current render goes back to draft (the
migration exception of CLAUDE.md §5 "State machine rules"). Completed projects keep their
stage and render.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_STAGES = "'script', 'storyboard', 'voiceover', 'render', 'completed'"
_NEW_STAGES = "'script', 'storyboard', 'voiceover', 'animation', 'render', 'completed'"
_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'generate_motion_prompts', 'generate_clip'"
_OLD_NARRATION_ONLY = (
    "language",
    "voice_name",
    "tts_provider",
    "narration_style",
    "aspect_ratio",
    "style_prompt",
    "target_duration_seconds",
)
_NEW_NARRATION_ONLY = (
    *_OLD_NARRATION_ONLY[:-1],
    "video_model_tier",
    "video_resolution",
    "mouth_motion",
    "target_duration_seconds",
)
_TIERS = "'lite', 'fast', 'standard'"
_RESOLUTIONS = "'720p', '1080p'"
_MOUTHS = "'talking', 'closed'"


def _settings_by_format(columns: Sequence[str]) -> str:
    return (
        "(format = 'narration' AND "
        + " AND ".join(f"{name} IS NOT NULL" for name in columns)
        + " AND is_subtitles_enabled IS NULL) OR (format = 'cartoon' AND "
        + " AND ".join(f"{name} IS NULL" for name in columns if name != "target_duration_seconds")
        + ")"
    )


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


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
    # Projects: video settings (narration only), the new stage.
    op.add_column("projects", sa.Column("video_model_tier", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("video_resolution", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("mouth_motion", sa.Text(), nullable=True))
    op.execute(
        "UPDATE projects SET video_model_tier = 'lite', video_resolution = '720p', "
        "mouth_motion = 'closed' WHERE format = 'narration'"
    )
    for column, values in (
        ("video_model_tier", _TIERS),
        ("video_resolution", _RESOLUTIONS),
        ("mouth_motion", _MOUTHS),
    ):
        op.create_check_constraint(
            op.f(f"ck_projects_{column}_valid"), "projects", f"{column} IN ({values})"
        )
    _replace_check("projects", "settings_by_format", _settings_by_format(_NEW_NARRATION_ONLY))
    _replace_check("projects", "stage_valid", f"stage IN ({_NEW_STAGES})")
    # Projects waiting for their render have no clips yet.
    op.execute(
        "UPDATE render_assets SET status = 'draft', updated_at = now() WHERE is_current "
        "AND status IN ('approved', 'pending_approval') "
        "AND project_id IN (SELECT id FROM projects WHERE stage = 'render')"
    )
    op.execute("UPDATE projects SET stage = 'animation', updated_at = now() WHERE stage = 'render'")

    # Series: video settings and the spending limit.
    op.add_column(
        "series",
        sa.Column("video_model_tier", sa.Text(), server_default="lite", nullable=False),
    )
    op.add_column(
        "series",
        sa.Column("video_resolution", sa.Text(), server_default="720p", nullable=False),
    )
    op.add_column(
        "series",
        sa.Column("mouth_motion", sa.Text(), server_default="talking", nullable=False),
    )
    op.add_column("series", sa.Column("spending_limit_usd", sa.Numeric(10, 4), nullable=True))
    for column, values in (
        ("video_model_tier", _TIERS),
        ("video_resolution", _RESOLUTIONS),
        ("mouth_motion", _MOUTHS),
    ):
        op.create_check_constraint(
            op.f(f"ck_series_{column}_valid"), "series", f"{column} IN ({values})"
        )

    op.add_column(
        "scenes", sa.Column("motion_prompt", sa.Text(), server_default="", nullable=False)
    )

    op.add_column("jobs", sa.Column("wait_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("jobs", sa.Column("estimated_cost_usd", sa.Numeric(10, 4), nullable=True))
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")

    op.create_table(
        "video_clip_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("prompt_snapshot", sa.Text(), nullable=True),
        sa.Column(
            "reference_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("resolution", sa.Text(), nullable=False),
        sa.Column("segment_seconds", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("target_duration_ms", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.Numeric(10, 4), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'generating', 'pending_approval', 'approved', 'failed')",
            name=op.f("ck_video_clip_assets_status_valid"),
        ),
        sa.CheckConstraint(
            "provider IN ('gemini', 'placeholder')",
            name=op.f("ck_video_clip_assets_provider_valid"),
        ),
        sa.CheckConstraint(f"tier IN ({_TIERS})", name=op.f("ck_video_clip_assets_tier_valid")),
        sa.CheckConstraint(
            f"resolution IN ({_RESOLUTIONS})", name=op.f("ck_video_clip_assets_resolution_valid")
        ),
        sa.ForeignKeyConstraint(
            ["scene_id"],
            ["scenes.id"],
            name=op.f("fk_video_clip_assets_scene_id_scenes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_clip_assets")),
        sa.UniqueConstraint("scene_id", "version", name="uq_video_clip_assets_scene_id_version"),
    )
    op.create_index(
        "uq_video_clip_assets_scene_id_current",
        "video_clip_assets",
        ["scene_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )

    op.create_table(
        "video_operations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("clip_asset_id", sa.Uuid(), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default="starting", nullable=False),
        sa.Column("operation_name", sa.Text(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('starting', 'running', 'succeeded', 'failed')",
            name=op.f("ck_video_operations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["clip_asset_id"],
            ["video_clip_assets.id"],
            name=op.f("fk_video_operations_clip_asset_id_video_clip_assets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_operations")),
        sa.UniqueConstraint(
            "clip_asset_id", "segment_index", name="uq_video_operations_clip_asset_id_segment"
        ),
        sa.UniqueConstraint("operation_name", name=op.f("uq_video_operations_operation_name")),
    )
    op.create_index("ix_video_operations_status", "video_operations", ["status"])

    op.create_table(
        "generation_costs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "units", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("cost_usd", sa.Numeric(10, 4), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "kind IN ('text', 'image', 'tts', 'video', 'voice_design')",
            name=op.f("ck_generation_costs_kind_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_generation_costs_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_generation_costs_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_generation_costs")),
    )
    op.create_index(op.f("ix_generation_costs_series_id"), "generation_costs", ["series_id"])
    op.create_index(op.f("ix_generation_costs_project_id"), "generation_costs", ["project_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_generation_costs_project_id"), table_name="generation_costs")
    op.drop_index(op.f("ix_generation_costs_series_id"), table_name="generation_costs")
    op.drop_table("generation_costs")
    op.drop_index("ix_video_operations_status", table_name="video_operations")
    op.drop_table("video_operations")
    op.drop_index("uq_video_clip_assets_scene_id_current", table_name="video_clip_assets")
    op.drop_table("video_clip_assets")
    op.execute("DELETE FROM jobs WHERE job_type IN ('generate_motion_prompts', 'generate_clip')")
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_column("jobs", "estimated_cost_usd")
    op.drop_column("jobs", "wait_count")
    op.drop_column("scenes", "motion_prompt")
    for column in ("mouth_motion", "video_resolution", "video_model_tier"):
        op.drop_constraint(op.f(f"ck_series_{column}_valid"), "series", type_="check")
    op.drop_column("series", "spending_limit_usd")
    op.drop_column("series", "mouth_motion")
    op.drop_column("series", "video_resolution")
    op.drop_column("series", "video_model_tier")
    op.execute("UPDATE projects SET stage = 'voiceover' WHERE stage = 'animation'")
    _replace_check("projects", "stage_valid", f"stage IN ({_OLD_STAGES})")
    _replace_check("projects", "settings_by_format", _settings_by_format(_OLD_NARRATION_ONLY))
    for column in ("mouth_motion", "video_resolution", "video_model_tier"):
        op.drop_constraint(op.f(f"ck_projects_{column}_valid"), "projects", type_="check")
    op.drop_column("projects", "mouth_motion")
    op.drop_column("projects", "video_resolution")
    op.drop_column("projects", "video_model_tier")
