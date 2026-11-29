"""Voice replacement notices (CLAUDE.md §5 "Visible voice replacements").

Every automatic voice change is recorded here as well as in the response that caused it,
so a change made outside a request (the edge-tts removal migration) is shown too. The UI
shows undismissed notices until the user dismisses them.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import VoiceReplacementReason
from app.db.models.voice_replacement import VoiceReplacement
from app.errors import InvalidInputError, NotFoundError
from app.services.ownership import is_visible
from app.services.project_loading import get_project, get_series


def record_voice_replacement(
    session: AsyncSession,
    *,
    reason: VoiceReplacementReason,
    previous_voice: str,
    new_voice: str,
    owner_id: uuid.UUID,
    series_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    character_id: uuid.UUID | None = None,
    character_name: str | None = None,
) -> VoiceReplacement:
    """Add a notice to the session (the caller commits it with the change). The owner is a
    series (its narrator or a character) or a narration project (its narrator)."""
    replacement = VoiceReplacement(
        owner_id=owner_id,
        series_id=series_id,
        project_id=project_id,
        character_id=character_id,
        character_name=character_name,
        previous_voice=previous_voice,
        new_voice=new_voice,
        reason=reason,
    )
    session.add(replacement)
    return replacement


async def list_voice_replacements(
    session: AsyncSession, *, series_id: uuid.UUID | None, project_id: uuid.UUID | None
) -> Sequence[VoiceReplacement]:
    """Undismissed notices of one series or one narration project, oldest first (rows of
    one change share a timestamp: the narrator first, then characters by name); 422 unless
    exactly one of the two is given."""
    if (series_id is None) == (project_id is None):
        raise InvalidInputError(
            "Give exactly one of series_id and project_id.",
            {"fields": ["series_id", "project_id"]},
        )
    # 404 for another user's series or project.
    if series_id is not None:
        await get_series(session, series_id)
    elif project_id is not None:
        await get_project(session, project_id)
    owner = (
        VoiceReplacement.series_id == series_id
        if series_id is not None
        else VoiceReplacement.project_id == project_id
    )
    statement = (
        select(VoiceReplacement)
        .where(owner, VoiceReplacement.dismissed_at.is_(None))
        .order_by(
            VoiceReplacement.created_at,
            VoiceReplacement.character_name.asc().nulls_first(),
            VoiceReplacement.id,
        )
    )
    return (await session.scalars(statement)).all()


async def dismiss_voice_replacement(session: AsyncSession, replacement_id: uuid.UUID) -> None:
    """Hide a notice; dismissing it again changes nothing. 404 for an unknown notice."""
    replacement = await session.get(VoiceReplacement, replacement_id, with_for_update=True)
    if replacement is None or not is_visible(replacement.owner_id):
        raise NotFoundError("Voice replacement not found.", {"replacement_id": str(replacement_id)})
    if replacement.dismissed_at is None:
        replacement.dismissed_at = datetime.now(UTC)
    await session.commit()
