"""ElevenLabs Sound Effects as a clip sound engine (M31b)

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-18 23:50:00.000000

`ambience_operations.provider` allows `elevenlabs_sfx`. Only a check widened; the
downgrade deletes the ElevenLabs sound operations and their jobs (their costs stay in the
ledger, provider `elevenlabs`, kind `ambience`, and the stored sounds stay on their clips).
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0038"
down_revision: str | Sequence[str] | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_PROVIDERS = "'placeholder', 'runpod_foley'"
_NEW_PROVIDERS = f"{_OLD_PROVIDERS}, 'elevenlabs_sfx'"


def _replace_provider_check(providers: str) -> None:
    constraint = op.f("ck_ambience_operations_provider_valid")
    op.drop_constraint(constraint, "ambience_operations", type_="check")
    op.create_check_constraint(constraint, "ambience_operations", f"provider IN ({providers})")


def upgrade() -> None:
    """Upgrade schema."""
    _replace_provider_check(_NEW_PROVIDERS)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM ambience_operations WHERE provider = 'elevenlabs_sfx'")
    op.execute(
        "DELETE FROM jobs WHERE job_type = 'generate_ambience' "
        "AND payload->>'provider' = 'elevenlabs_sfx'"
    )
    _replace_provider_check(_OLD_PROVIDERS)
