"""A refund removes unused credits (M52 follow-up)

Revision ID: 0066
Revises: 0065
Create Date: 2026-11-25 18:00:00.000000

- `billing_transactions.refund_adjustment_ids` (JSONB list, default `[]`): the provider's
  refunds (Paddle adjustment ids) already applied to a payment, so one delivered twice changes
  nothing.
- `email_messages.kind` and `notifications.event` allow `credits_removed`: a refund took back
  unused credits (a subscription period's or a pack's).

Only additions; the downgrade deletes the new emails and notifications, then restores the
constraints and drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0066"
down_revision: str | Sequence[str] | None = "0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EMAIL_KINDS = (
    "'welcome', 'video_ready', 'export_ready', 'work_paused', 'credits_returned', "
    "'credits_gifted', 'balance_low', {extra}'account_deleted', 'admin_digest', 'admin_alert'"
)
_EVENTS = (
    "'video_ready', 'export_ready', 'work_paused', 'credits_returned', 'credits_gifted', "
    "'balance_low'{extra}"
)


def _email_check(extra: str) -> str:
    return f"kind IN ({_EMAIL_KINDS.format(extra=extra)})"


def _event_check(extra: str) -> str:
    return f"event IN ({_EVENTS.format(extra=extra)})"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "billing_transactions",
        sa.Column(
            "refund_adjustment_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.drop_constraint(op.f("ck_email_messages_kind_valid"), "email_messages", type_="check")
    op.create_check_constraint(
        op.f("ck_email_messages_kind_valid"),
        "email_messages",
        _email_check("'credits_removed', "),
    )
    op.drop_constraint(op.f("ck_notifications_event_valid"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_event_valid"),
        "notifications",
        _event_check(", 'credits_removed'"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM notifications WHERE event = 'credits_removed'")
    op.execute("DELETE FROM email_messages WHERE kind = 'credits_removed'")
    op.drop_constraint(op.f("ck_notifications_event_valid"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_event_valid"), "notifications", _event_check("")
    )
    op.drop_constraint(op.f("ck_email_messages_kind_valid"), "email_messages", type_="check")
    op.create_check_constraint(
        op.f("ck_email_messages_kind_valid"), "email_messages", _email_check("")
    )
    op.drop_column("billing_transactions", "refund_adjustment_ids")
