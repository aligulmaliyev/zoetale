"""Clips started early, and RunPod's queue state (M36 A)

Revision ID: 0047
Revises: 0046
Create Date: 2026-11-20 12:00:00.000000

`series.auto_start_clips` and `projects.auto_start_clips` (default false): a scene's clip
starts as soon as its image and speech are approved; `projects.auto_clips_remaining_usd`:
what is left of the total the user saw when switching it on (narration).
`video_operations.provider_status` and `execution_ms`: RunPod's state from the last poll,
for the queue's ETA. Only additions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0047"
down_revision: str | Sequence[str] | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    for table in ("series", "projects"):
        op.add_column(
            table,
            sa.Column("auto_start_clips", sa.Boolean(), server_default=sa.false(), nullable=False),
        )
    op.add_column(
        "projects", sa.Column("auto_clips_remaining_usd", sa.Numeric(10, 4), nullable=True)
    )
    op.add_column("video_operations", sa.Column("provider_status", sa.Text(), nullable=True))
    op.add_column("video_operations", sa.Column("execution_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("video_operations", "execution_ms")
    op.drop_column("video_operations", "provider_status")
    op.drop_column("projects", "auto_clips_remaining_usd")
    for table in ("projects", "series"):
        op.drop_column(table, "auto_start_clips")
