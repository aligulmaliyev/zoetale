"""Likeness consent on uploads (M52)

Revision ID: 0063
Revises: 0062
Create Date: 2026-11-25 09:00:00.000000

- `character_photos.likeness_consent_at`: when the user confirmed that every person in the
  photo agreed to the use of their likeness. Every photo uploaded before M52 needed M29's
  required confirmation (the person's permission), so it gets its upload's time;
- `image_assets.likeness_consent_at`: the same for an image the user uploaded for a scene
  (null for generated images and for uploads before M52, which asked for none).

Only additions; the downgrade drops both columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0063"
down_revision: str | Sequence[str] | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "character_photos",
        sa.Column("likeness_consent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "image_assets",
        sa.Column("likeness_consent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("UPDATE character_photos SET likeness_consent_at = created_at")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("image_assets", "likeness_consent_at")
    op.drop_column("character_photos", "likeness_consent_at")
