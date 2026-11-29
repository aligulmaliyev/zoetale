"""Library characters in narration projects (M34)

Revision ID: 0044
Revises: 0043
Create Date: 2026-11-19 20:00:00.000000

A narration project may cast up to four characters of its owner's library
(`project_characters`, visual only); its scenes show them through the existing
`scene_characters`. Only a new table: nothing existing changes. The downgrade drops the
table and the narration scenes' character links, which the code before M34 does not use.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0044"
down_revision: str | Sequence[str] | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "project_characters",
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
            name=op.f("fk_project_characters_character_id_characters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_characters_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_characters")),
        sa.UniqueConstraint(
            "project_id", "character_id", name="uq_project_characters_project_id_character_id"
        ),
        sa.UniqueConstraint(
            "project_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name="uq_project_characters_project_id_position",
        ),
    )
    op.create_index(
        op.f("ix_project_characters_character_id"),
        "project_characters",
        ["character_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "DELETE FROM scene_characters WHERE scene_id IN ("
        "SELECT scenes.id FROM scenes JOIN projects ON projects.id = scenes.project_id "
        "WHERE projects.format = 'narration')"
    )
    op.drop_index(op.f("ix_project_characters_character_id"), table_name="project_characters")
    op.drop_table("project_characters")
