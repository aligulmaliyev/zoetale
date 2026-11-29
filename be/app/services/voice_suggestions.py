"""Open voice suggestions (M16): discarding them and their sample files.

Kept apart from `voice_design_service` so a series' provider change (M28) can discard them
without importing the Voice Design sweep and the key service.
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import VoiceSuggestionStatus
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import StorageError
from app.services.state_machine import set_voice_suggestion_status
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)


async def discard_open_suggestions(session: AsyncSession, character_id: uuid.UUID) -> list[str]:
    """Discard every open voice suggestion of the character (a new round replaces them);
    its designed candidate stays open. Does not commit; returns the sample paths."""
    suggestions = await session.scalars(
        select(VoiceSuggestion).where(
            VoiceSuggestion.character_id == character_id,
            VoiceSuggestion.status == VoiceSuggestionStatus.open,
        )
    )
    paths: list[str] = []
    for suggestion in suggestions:
        set_voice_suggestion_status(suggestion, VoiceSuggestionStatus.discarded)
        paths.append(suggestion.sample_path)
    return paths


async def remove_samples(storage: LocalStorage, paths: list[str]) -> None:
    """Delete discarded samples after the commit; a failure is logged, never raised (the
    rows are already discarded and nothing refers to the files)."""
    for path in paths:
        try:
            await storage.remove_file(path)
        except StorageError as error:
            logger.warning("Could not remove discarded voice sample %s: %s", path, error.message)
