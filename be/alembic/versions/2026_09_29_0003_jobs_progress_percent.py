"""jobs.progress_percent: render progress (0-100) reported while a job runs

Revision ID: 0003
Revises: 0002
Create Date: 2026-09-29 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("jobs", sa.Column("progress_percent", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_jobs_progress_percent_range"),
        "jobs",
        "progress_percent BETWEEN 0 AND 100",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_jobs_progress_percent_range"), "jobs", type_="check")
    op.drop_column("jobs", "progress_percent")
