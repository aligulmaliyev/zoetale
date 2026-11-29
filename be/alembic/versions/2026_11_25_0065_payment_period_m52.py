"""The subscription period a payment paid (M52)

Revision ID: 0065
Revises: 0064
Create Date: 2026-11-25 13:00:00.000000

- `billing_transactions.period_start`: the start of the subscription period a payment paid
  (Paddle's `billing_period.starts_at`); null for credit packs. Paddle moves a subscription
  to its next period before it charges it, and a failed charge leaves it there (past due),
  so a period's credits are granted only once a payment of that period went through.

Payments made before have none (production took no payments yet: `BILLING_PROVIDER=off`).
Only an addition; the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0065"
down_revision: str | Sequence[str] | None = "0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "billing_transactions",
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("billing_transactions", "period_start")
