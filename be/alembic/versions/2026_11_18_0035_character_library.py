"""Character library and characters from photos (M29)

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-18 18:00:00.000000

A user's character library is a hidden series (`series.is_library`, at most one per user)
whose characters can be copied into series. Characters gain their own style prompt (library
characters), a source (described / photo), the library character they were copied from with
the views used, and the photo consent time; `character_photos` holds the user's photos,
stored without metadata. Two job types. Only columns and a table are added.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0035"
down_revision: str | Sequence[str] | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES = (
    "'generate_script', 'generate_image', 'generate_audio', 'render_video', "
    "'generate_line_audio', 'preview_voice', 'generate_character_design', 'design_voice', "
    "'draft_character', 'suggest_voices', 'generate_motion_prompts', 'generate_clip', "
    "'export_series_zip', 'render_compilation', 'restore_ambience', 'import_music', "
    "'generate_music', 'rewrite_scene', 'sample_voice', 'make_camera_clip', 'import_clip', "
    "'render_short', 'write_publish_kit', 'generate_thumbnail', 'dub_project', "
    "'detect_character_regions'"
)
_NEW_JOB_TYPES = f"{_OLD_JOB_TYPES}, 'describe_character_photos', 'import_character_photo'"


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "series",
        sa.Column("is_library", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index(
        "uq_series_owner_id_library",
        "series",
        ["owner_id"],
        unique=True,
        postgresql_where=sa.text("is_library"),
    )
    op.add_column("characters", sa.Column("style_prompt", sa.Text(), nullable=True))
    op.add_column(
        "characters",
        sa.Column("source", sa.Text(), server_default="described", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_characters_source_valid"), "characters", "source IN ('described', 'photo')"
    )
    op.add_column("characters", sa.Column("library_character_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_characters_library_character_id"), "characters", ["library_character_id"]
    )
    op.create_foreign_key(
        op.f("fk_characters_library_character_id_characters"),
        "characters",
        "characters",
        ["library_character_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "characters",
        sa.Column("library_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "characters",
        sa.Column("photo_rights_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "character_photos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("orientation", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_character_photos_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_character_photos")),
        sa.UniqueConstraint(
            "character_id",
            "position",
            name="uq_character_photos_character_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index(op.f("ix_character_photos_character_id"), "character_photos", ["character_id"])
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_NEW_JOB_TYPES})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "DELETE FROM jobs WHERE job_type IN ('describe_character_photos', 'import_character_photo')"
    )
    _replace_check("jobs", "job_type_valid", f"job_type IN ({_OLD_JOB_TYPES})")
    op.drop_index(op.f("ix_character_photos_character_id"), table_name="character_photos")
    op.drop_table("character_photos")
    op.drop_column("characters", "photo_rights_confirmed_at")
    op.drop_column("characters", "library_snapshot")
    op.drop_constraint(
        op.f("fk_characters_library_character_id_characters"), "characters", type_="foreignkey"
    )
    op.drop_index(op.f("ix_characters_library_character_id"), table_name="characters")
    op.drop_column("characters", "library_character_id")
    op.drop_constraint(op.f("ck_characters_source_valid"), "characters", type_="check")
    op.drop_column("characters", "source")
    op.drop_column("characters", "style_prompt")
    op.drop_index("uq_series_owner_id_library", table_name="series")
    op.drop_column("series", "is_library")
