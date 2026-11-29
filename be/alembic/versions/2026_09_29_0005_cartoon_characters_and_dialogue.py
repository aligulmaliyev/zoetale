"""cartoon format: characters, dialogue lines, per-line audio

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-29 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

_OLD_STAGES = "'script', 'storyboard', 'voiceover', 'render', 'completed'"
_NEW_STAGES = "'script', 'characters', 'storyboard', 'voiceover', 'render', 'completed'"
_OLD_JOB_TYPES = "'generate_script', 'generate_image', 'generate_audio', 'render_video'"
_NEW_JOB_TYPES = (
    f"{_OLD_JOB_TYPES}, 'generate_character_image', 'generate_line_audio', 'preview_voice'"
)


def _replace_check(table: str, column: str, allowed_values: str) -> None:
    name = op.f(f"ck_{table}_{column}_valid")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"{column} IN ({allowed_values})")


# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "characters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("personality", sa.Text(), server_default="", nullable=False),
        sa.Column("visual_description", sa.Text(), nullable=False),
        sa.Column("voice_name", sa.Text(), nullable=False),
        sa.Column("voice_style", sa.Text(), server_default="", nullable=False),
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
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_characters_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_characters")),
        sa.UniqueConstraint(
            "project_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_characters_project_id_position",
        ),
    )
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
    op.create_table(
        "dialogue_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("style", sa.Text(), server_default="", nullable=False),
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
            name=op.f("fk_dialogue_lines_character_id_characters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["scene_id"],
            ["scenes.id"],
            name=op.f("fk_dialogue_lines_scene_id_scenes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dialogue_lines")),
        sa.UniqueConstraint(
            "scene_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_dialogue_lines_scene_id_position",
        ),
    )
    op.create_index(
        op.f("ix_dialogue_lines_character_id"), "dialogue_lines", ["character_id"], unique=False
    )
    op.create_table(
        "scene_characters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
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
            name=op.f("fk_scene_characters_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["scene_id"],
            ["scenes.id"],
            name=op.f("fk_scene_characters_scene_id_scenes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_characters")),
        sa.UniqueConstraint(
            "scene_id", "character_id", name="uq_scene_characters_scene_id_character_id"
        ),
        sa.UniqueConstraint(
            "scene_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_scene_characters_scene_id_position",
        ),
    )
    op.create_index(
        op.f("ix_scene_characters_character_id"), "scene_characters", ["character_id"], unique=False
    )
    op.create_table(
        "line_audio_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("line_id", sa.Uuid(), nullable=False),
        sa.Column("prompt_snapshot", sa.Text(), nullable=True),
        sa.Column("voice_snapshot", sa.Text(), nullable=True),
        sa.Column("style_snapshot", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("subtitle_path", sa.Text(), nullable=True),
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
            name=op.f("ck_line_audio_assets_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["line_id"],
            ["dialogue_lines.id"],
            name=op.f("fk_line_audio_assets_line_id_dialogue_lines"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_line_audio_assets")),
        sa.UniqueConstraint("line_id", "version", name="uq_line_audio_assets_line_id_version"),
    )
    op.create_index(
        "uq_line_audio_assets_line_id_current",
        "line_audio_assets",
        ["line_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    # Existing projects are narration projects.
    op.add_column(
        "projects", sa.Column("format", sa.Text(), server_default="narration", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_projects_format_valid"), "projects", "format IN ('narration', 'cartoon')"
    )
    _replace_check("projects", "stage", _NEW_STAGES)
    _replace_check("jobs", "job_type", _NEW_JOB_TYPES)


def downgrade() -> None:
    """Downgrade schema. Cartoon projects and jobs of the new types are deleted first."""
    op.execute("DELETE FROM projects WHERE format = 'cartoon'")
    op.execute(
        "DELETE FROM jobs WHERE job_type IN "
        "('generate_character_image', 'generate_line_audio', 'preview_voice')"
    )
    _replace_check("jobs", "job_type", _OLD_JOB_TYPES)
    _replace_check("projects", "stage", _OLD_STAGES)
    op.drop_constraint(op.f("ck_projects_format_valid"), "projects", type_="check")
    op.drop_column("projects", "format")
    op.drop_index(
        "uq_line_audio_assets_line_id_current",
        table_name="line_audio_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("line_audio_assets")
    op.drop_index(op.f("ix_scene_characters_character_id"), table_name="scene_characters")
    op.drop_table("scene_characters")
    op.drop_index(op.f("ix_dialogue_lines_character_id"), table_name="dialogue_lines")
    op.drop_table("dialogue_lines")
    op.drop_index(
        "uq_character_image_assets_character_id_current",
        table_name="character_image_assets",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_table("character_image_assets")
    op.drop_table("characters")
