"""What a clip was sampled with (M37 A)

Revision ID: 0050
Revises: 0049
Create Date: 2026-11-20 18:00:00.000000

`video_clip_assets.generation` (jsonb, null): `{"seed", "nag": {"prompt", "scale", "tau",
"alpha"} | null}` of a clip version made by an engine; null for camera moves, uploads, and
clips made before M37. Only an addition.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0050"
down_revision: str | Sequence[str] | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "video_clip_assets",
        sa.Column("generation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("video_clip_assets", "generation")
