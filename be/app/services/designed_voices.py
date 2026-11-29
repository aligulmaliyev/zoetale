"""Which Voice Design voices are still used (CLAUDE.md §8 "Release").

Called in the same transaction as every change that can stop (or start) using a voice: a
character's voice, a character or series deletion, a narrator voice (series or narration
project), a project deletion. A voice nobody uses is released; the background sweep then
deletes it on Google (`voice_design_service.sweep_designed_voices`).
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import DesignedVoiceStatus
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.project import Project
from app.db.models.series import Series
from app.services.state_machine import set_designed_voice_status

_TRACKED_STATUSES = (
    DesignedVoiceStatus.candidate,
    DesignedVoiceStatus.in_use,
    DesignedVoiceStatus.released,
)


def now_utc() -> datetime:
    return datetime.now(UTC)


async def voice_ids_in_use(session: AsyncSession, voice_ids: list[str]) -> set[str]:
    """Those of `voice_ids` that a character, a series narrator, or a narration project
    speaks with."""
    if not voice_ids:
        return set()
    rows = await session.scalars(
        union(
            select(Character.voice_name).where(Character.voice_name.in_(voice_ids)),
            select(Series.voice_name).where(Series.voice_name.in_(voice_ids)),
            select(Project.voice_name).where(Project.voice_name.in_(voice_ids)),
        )
    )
    return {voice_id for voice_id in rows if voice_id is not None}


async def sync_designed_voices(session: AsyncSession) -> list[DesignedVoice]:
    """Release every designed voice nobody uses any more (candidates wait for the user
    instead), and mark a released or candidate voice that is used (again) as in use.
    Flushes first; does not commit. Returns the voices it released."""
    await session.flush()
    voices = list(
        await session.scalars(
            select(DesignedVoice).where(DesignedVoice.status.in_(_TRACKED_STATUSES))
        )
    )
    used = await voice_ids_in_use(session, [voice.voice_id for voice in voices])
    now = now_utc()
    released: list[DesignedVoice] = []
    for voice in voices:
        is_used = voice.voice_id in used
        if is_used and voice.status is not DesignedVoiceStatus.in_use:
            set_designed_voice_status(voice, DesignedVoiceStatus.in_use, now=now)
        elif not is_used and voice.status is DesignedVoiceStatus.in_use:
            set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now)
            released.append(voice)
    return released


async def release_candidates(
    session: AsyncSession,
    *,
    character_id: uuid.UUID | None = None,
    series_id: uuid.UUID | None = None,
) -> None:
    """Release the open candidates of a character (or of every character of a series),
    e.g. before it is deleted. Does not commit."""
    statement = select(DesignedVoice).where(DesignedVoice.status == DesignedVoiceStatus.candidate)
    if character_id is not None:
        statement = statement.where(DesignedVoice.character_id == character_id)
    if series_id is not None:
        statement = statement.where(DesignedVoice.series_id == series_id)
    now = now_utc()
    for voice in await session.scalars(statement):
        set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now)
