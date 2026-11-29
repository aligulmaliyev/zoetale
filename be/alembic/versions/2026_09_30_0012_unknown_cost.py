"""Generation costs with an unknown price (Voice Design)

Revision ID: 0012
Revises: 0011
Create Date: 2026-09-30 21:00:00.000000

`generation_costs.cost_usd` becomes nullable: null means the call was made (and may be billed)
but its price is unknown, as for Voice Design, which has no published price. Such rows were
written as 0 before; they become null.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("generation_costs", "cost_usd", existing_type=sa.Numeric(10, 4), nullable=True)
    op.execute("UPDATE generation_costs SET cost_usd = NULL WHERE kind = 'voice_design'")


def downgrade() -> None:
    op.execute("UPDATE generation_costs SET cost_usd = 0 WHERE cost_usd IS NULL")
    op.alter_column("generation_costs", "cost_usd", existing_type=sa.Numeric(10, 4), nullable=False)
