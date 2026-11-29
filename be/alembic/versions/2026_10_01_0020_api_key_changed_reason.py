"""Voice replacements: a new reason, `api_key_changed`

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-01 10:30:00.000000

A designed voice lives in the Google project of the key that made it. When a user's new key
(or no key) cannot reach it, characters and narrators using it get a default voice, and each
change is recorded with this reason.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_voice_replacements_reason_valid"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f(_NAME), "voice_replacements", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "voice_replacements", "reason IN ('edge_tts_removed', 'api_key_changed')"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM voice_replacements WHERE reason = 'api_key_changed'")
    op.drop_constraint(op.f(_NAME), "voice_replacements", type_="check")
    op.create_check_constraint(op.f(_NAME), "voice_replacements", "reason IN ('edge_tts_removed')")
