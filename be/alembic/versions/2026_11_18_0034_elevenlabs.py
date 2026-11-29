"""ElevenLabs voices (M28): a second TTS provider, audio tags, real word timings

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-18 12:00:00.000000

`tts_provider` gains `elevenlabs` (series and narration projects) and voice replacements
gain the reason `tts_provider_changed`. Dialogue lines get `audio_tags` (0-2 ElevenLabs
tags, empty for every existing line), and scene and line audio get `words_path` (word
timings, null for every existing version). Nothing is moved or deleted.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0034"
down_revision: str | Sequence[str] | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_PROVIDERS = "'gemini'"
_NEW_PROVIDERS = "'gemini', 'elevenlabs'"
_OLD_REASONS = "'edge_tts_removed', 'api_key_changed'"
_NEW_REASONS = "'edge_tts_removed', 'api_key_changed', 'tts_provider_changed'"


def _replace_checks(providers: str, reasons: str) -> None:
    for table in ("series", "projects"):
        op.drop_constraint(op.f(f"ck_{table}_tts_provider_valid"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_tts_provider_valid"), table, f"tts_provider IN ({providers})"
        )
    op.drop_constraint(
        op.f("ck_voice_replacements_reason_valid"), "voice_replacements", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_voice_replacements_reason_valid"), "voice_replacements", f"reason IN ({reasons})"
    )


def upgrade() -> None:
    """Upgrade schema."""
    _replace_checks(_NEW_PROVIDERS, _NEW_REASONS)
    op.add_column(
        "dialogue_lines",
        sa.Column(
            "audio_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("audio_assets", sa.Column("words_path", sa.Text(), nullable=True))
    op.add_column("line_audio_assets", sa.Column("words_path", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema. Fails while a row still uses ElevenLabs (switch it back first)."""
    op.drop_column("line_audio_assets", "words_path")
    op.drop_column("audio_assets", "words_path")
    op.drop_column("dialogue_lines", "audio_tags")
    _replace_checks(_OLD_PROVIDERS, _OLD_REASONS)
