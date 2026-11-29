"""Coupon billing intervals (M52)

Revision ID: 0064
Revises: 0063
Create Date: 2026-11-25 12:00:00.000000

- `coupons.intervals`: the billing intervals a coupon applies to (`["month"]`, `["year"]`);
  empty means every interval. The founding coupon is 30 % off the first 3 months, so its
  Paddle discount names only the monthly prices; a yearly checkout with it is refused here
  instead of in Paddle's overlay.

Only an addition; the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0064"
down_revision: str | Sequence[str] | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "coupons",
        sa.Column(
            "intervals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("coupons", "intervals")
