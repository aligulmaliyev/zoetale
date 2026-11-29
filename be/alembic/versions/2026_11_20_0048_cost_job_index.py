"""An index on generation_costs.job_id (M36 B)

Revision ID: 0048
Revises: 0047
Create Date: 2026-11-20 13:00:00.000000

Reservations subtract what each queued or running paid job has already recorded, and the
estimates read it per job; without an index every such read scans the ledger. Only an
addition.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0048"
down_revision: str | Sequence[str] | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        op.f("ix_generation_costs_job_id"), "generation_costs", ["job_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_generation_costs_job_id"), table_name="generation_costs")
