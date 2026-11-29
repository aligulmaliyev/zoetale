"""series: characters with design views and turnaround, episodes with a cast

Existing cartoon projects (test data from milestone 11) are deleted first; their storage
folders are removed separately, by exact path (the migration touches only the database).

Revision ID: 0006
Revises: 0005
Create Date: 2026-09-29 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STAGES_WITH_CHARACTERS = "'script', 'characters', 'storyboard', 'voiceover', 'render', 'completed'"
_STAGES = "'script', 'storyboard', 'voiceover', 'render', 'completed'"
_BASE_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice'"
)
_OLD_JOB_TYPES = f"{_BASE_JOB_TYPES}, 'generate_character_image'"
_NEW_JOB_TYPES = f"{_BASE_JOB_TYPES}, 'generate_character_design'"
_NARRATION_ONLY_COLUMNS = (
    "language",
    "voice_name",
    "tts_provider",
    "narration_style",
    "aspect_ratio",
    "style_prompt",
    "target_duration_seconds",
)
_SETTINGS_BY_FORMAT = (
    "(format = 'narration' AND "
    + " AND ".join(f"{name} IS NOT NULL" for name in _NARRATION_ONLY_COLUMNS)
    + " AND is_subtitles_enabled IS NULL) OR (format = 'cartoon' AND "
    + " AND ".join(
        f"{name} IS NULL" for name in _NARRATION_ONLY_COLUMNS if name != "target_duration_seconds"
    )
    + ")"
)


def _replace_check(table: str, column: str, allowed_values: str) -> None:
    name = op.f(f"ck_{table}_{column}_valid")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"{column} IN ({allowed_values})")


def upgrade() -> None:
    """Upgrade schema."""
    # Milestone 11 cartoon projects are test data: drop them (characters, reference
    # images, dialogue, line audio, and jobs cascade).
    op.execute(
        "DELETE FROM jobs WHERE project_id IN (SELECT id FROM projects WHERE format = 'cartoon')"
    )
    op.execute("DELETE FROM projects WHERE format = 'cartoon'")
    op.execute("DELETE FROM jobs WHERE job_type = 'generate_character_image'")
    op.create_table(
        "series",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("world_description", sa.Text(), server_default="", nullable=False),
        sa.Column("tone", sa.Text(), server_default="", nullable=False),
        sa.Column("target_audience", sa.Text(), server_default="", nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("aspect_ratio", sa.Text(), nullable=False),
        sa.Column("style_prompt", sa.Text(), server_default="", nullable=False),
        sa.Column("tts_provider", sa.Text(), nullable=False),
        sa.Column("voice_name", sa.Text(), nullable=False),
        sa.Column("narration_style", sa.Text(), server_default="", nullable=False),
        sa.Column("target_episode_duration_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "is_subtitles_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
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
        sa.CheckConstraint(
            "tts_provider IN ('edge', 'gemini')", name=op.f("ck_series_tts_provider_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series")),
    )
    op.create_table(
        "series_style_images",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_series_style_images_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series_style_images")),
        sa.UniqueConstraint(
            "series_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_series_style_images_series_id_position",
        ),
    )
    op.create_table(
        "character_design_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("view", sa.Text(), nullable=False),
        sa.Column("prompt_snapshot", sa.Text(), nullable=True),
        sa.Column(
            "reference_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('draft', 'generating', 'pending_approval', 'approved', 'failed')",
            name=op.f("ck_character_design_assets_status_valid"),
        ),
        sa.CheckConstraint(
            "view IN ('main', 'three_quarter', 'side', 'back')",
            name=op.f("ck_character_design_assets_view_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_character_design_assets_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_character_design_assets")),
        sa.UniqueConstraint(
            "character_id",
            "view",
            "version",
            name="uq_character_design_assets_character_id_view_version",
        ),
    )
    op.create_index(
        "uq_character_design_assets_character_id_view_current",
        "character_design_assets",
        ["character_id", "view"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "episode_characters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_episode_characters_character_id_characters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_episode_characters_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_episode_characters")),
        sa.UniqueConstraint(
            "project_id", "character_id", name="uq_episode_characters_project_id_character_id"
        ),
        sa.UniqueConstraint(
            "project_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_episode_characters_project_id_position",
        ),
    )
    op.create_index(
        op.f("ix_episode_characters_character_id"),
        "episode_characters",
        ["character_id"],
        unique=False,
    )
    op.drop_index(
        "uq_character_image_assets_character_id_current",
        table_name="character_image_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("character_image_assets")
    op.add_column("characters", sa.Column("series_id", sa.Uuid(), nullable=False))
    op.add_column("characters", sa.Column("voice_design_prompt", sa.Text(), nullable=True))
    op.drop_constraint("uq_characters_project_id_position", "characters", type_="unique")
    op.create_unique_constraint(
        "uq_characters_series_id_position",
        "characters",
        ["series_id", "position"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.drop_constraint(op.f("fk_characters_project_id_projects"), "characters", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_characters_series_id_series"),
        "characters",
        "series",
        ["series_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("characters", "project_id")
    op.add_column(
        "image_assets",
        sa.Column(
            "reference_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("jobs", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.alter_column("jobs", "project_id", existing_type=sa.UUID(), nullable=True)
    op.create_index(op.f("ix_jobs_series_id"), "jobs", ["series_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_jobs_series_id_series"),
        "jobs",
        "series",
        ["series_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column("projects", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.add_column("projects", sa.Column("is_subtitles_enabled", sa.Boolean(), nullable=True))
    op.alter_column("projects", "language", existing_type=sa.TEXT(), nullable=True)
    op.alter_column("projects", "voice_name", existing_type=sa.TEXT(), nullable=True)
    op.alter_column("projects", "tts_provider", existing_type=sa.TEXT(), nullable=True)
    op.alter_column(
        "projects",
        "narration_style",
        existing_type=sa.TEXT(),
        nullable=True,
        existing_server_default=sa.text("''::text"),
    )
    op.alter_column("projects", "aspect_ratio", existing_type=sa.TEXT(), nullable=True)
    op.alter_column("projects", "style_prompt", existing_type=sa.TEXT(), nullable=True)
    op.alter_column(
        "projects", "target_duration_seconds", existing_type=sa.INTEGER(), nullable=True
    )
    op.create_index(op.f("ix_projects_series_id"), "projects", ["series_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_projects_series_id_series"),
        "projects",
        "series",
        ["series_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        op.f("fk_scene_characters_character_id_characters"), "scene_characters", type_="foreignkey"
    )
    op.create_foreign_key(
        op.f("fk_scene_characters_character_id_characters"),
        "scene_characters",
        "characters",
        ["character_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_projects_episode_has_series"),
        "projects",
        "(series_id IS NOT NULL) = (format = 'cartoon')",
    )
    op.create_check_constraint(
        op.f("ck_projects_settings_by_format"), "projects", _SETTINGS_BY_FORMAT
    )
    op.create_check_constraint(
        op.f("ck_jobs_one_owner"), "jobs", "num_nonnulls(project_id, series_id) = 1"
    )
    _replace_check("projects", "stage", _STAGES)
    _replace_check("jobs", "job_type", _NEW_JOB_TYPES)


def downgrade() -> None:
    """Downgrade schema. Every series (with its characters and episodes) is deleted."""
    op.execute("DELETE FROM jobs WHERE series_id IS NOT NULL")
    op.execute("DELETE FROM jobs WHERE job_type = 'generate_character_design'")
    op.execute("DELETE FROM projects WHERE format = 'cartoon'")
    op.execute("DELETE FROM series")
    _replace_check("jobs", "job_type", _OLD_JOB_TYPES)
    _replace_check("projects", "stage", _STAGES_WITH_CHARACTERS)
    op.drop_constraint(op.f("ck_jobs_one_owner"), "jobs", type_="check")
    op.drop_constraint(op.f("ck_projects_settings_by_format"), "projects", type_="check")
    op.drop_constraint(op.f("ck_projects_episode_has_series"), "projects", type_="check")
    op.drop_constraint(
        op.f("fk_scene_characters_character_id_characters"), "scene_characters", type_="foreignkey"
    )
    op.create_foreign_key(
        op.f("fk_scene_characters_character_id_characters"),
        "scene_characters",
        "characters",
        ["character_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(op.f("fk_projects_series_id_series"), "projects", type_="foreignkey")
    op.drop_index(op.f("ix_projects_series_id"), table_name="projects")
    for name in ("target_duration_seconds", "style_prompt", "aspect_ratio", "narration_style"):
        op.alter_column("projects", name, nullable=False)
    for name in ("tts_provider", "voice_name", "language"):
        op.alter_column("projects", name, nullable=False)
    op.drop_column("projects", "is_subtitles_enabled")
    op.drop_column("projects", "series_id")
    op.drop_constraint(op.f("fk_jobs_series_id_series"), "jobs", type_="foreignkey")
    op.drop_index(op.f("ix_jobs_series_id"), table_name="jobs")
    op.alter_column("jobs", "project_id", existing_type=sa.UUID(), nullable=False)
    op.drop_column("jobs", "series_id")
    op.drop_column("image_assets", "reference_snapshot")
    op.drop_index(op.f("ix_episode_characters_character_id"), table_name="episode_characters")
    op.drop_table("episode_characters")
    op.drop_index(
        "uq_character_design_assets_character_id_view_current",
        table_name="character_design_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("character_design_assets")
    op.add_column("characters", sa.Column("project_id", sa.Uuid(), nullable=False))
    op.drop_constraint(op.f("fk_characters_series_id_series"), "characters", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_characters_project_id_projects"),
        "characters",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("uq_characters_series_id_position", "characters", type_="unique")
    op.create_unique_constraint(
        "uq_characters_project_id_position",
        "characters",
        ["project_id", "position"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.drop_column("characters", "voice_design_prompt")
    op.drop_column("characters", "series_id")
    op.create_table(
        "character_image_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("prompt_snapshot", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('draft', 'generating', 'pending_approval', 'approved', 'failed')",
            name=op.f("ck_character_image_assets_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_character_image_assets_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_character_image_assets")),
        sa.UniqueConstraint(
            "character_id", "version", name="uq_character_image_assets_character_id_version"
        ),
    )
    op.create_index(
        "uq_character_image_assets_character_id_current",
        "character_image_assets",
        ["character_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("series_style_images")
    op.drop_table("series")
