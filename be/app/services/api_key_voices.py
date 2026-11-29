"""Designed voices when a user's key changes (CLAUDE.md §5 "Gemini key", M22).

A designed voice exists only in the Google project of the key that made it. When a user
saves a new key, every voice made with their previous key (or with the server's
development key) is looked up with the new key, a free call (`VoiceDesigner.has_voice`),
before anything is locked:
- found: the voice is rebound to the new key (same project);
- not found (or the key was removed): an open candidate is released; a voice in use is
  replaced everywhere it is used (characters, series narrators, narration projects) by a
  default voice, each change recorded as a visible voice replacement (`api_key_changed`)
  with the usual invalidations; it is then released.
Released voices stay bound to the key that made them, so the sweep deletes them with it.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import DesignedVoiceStatus, ProjectFormat, ProjectStage, VoiceReplacementReason
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.project import Project
from app.db.models.series import Series
from app.providers.base import VoiceDesigner
from app.services.character_service import default_voice
from app.services.designed_voices import now_utc, sync_designed_voices
from app.services.project_loading import get_project, get_series_scope
from app.services.project_settings import effective_settings
from app.services.series_service import narrator_speech
from app.services.state_machine import (
    Invalidation,
    apply_character_edit,
    apply_series_voice_change,
    apply_voice_change,
    set_designed_voice_status,
)
from app.services.voice_replacements import record_voice_replacement
from app.services.voice_service import TtsProviders, pick_character_voices


async def voices_of_key(
    session: AsyncSession,
    user_id: uuid.UUID,
    api_key_id: uuid.UUID | None,
    *,
    include_development_key: bool,
) -> list[DesignedVoice]:
    """The user's designed voices not deleted on Google that were made with `api_key_id`
    (and, with `include_development_key`, with the server's development key)."""
    made_with = [DesignedVoice.api_key_id == api_key_id] if api_key_id is not None else []
    if include_development_key:
        made_with.append(DesignedVoice.api_key_id.is_(None))
    if not made_with:
        return []
    statement = (
        select(DesignedVoice)
        .where(
            DesignedVoice.owner_id == user_id,
            DesignedVoice.status != DesignedVoiceStatus.deleted,
            or_(*made_with),
        )
        .order_by(DesignedVoice.created_at)
    )
    return list((await session.scalars(statement)).all())


async def reachable_voice_ids(designer: VoiceDesigner, voice_ids: Sequence[str]) -> set[str]:
    """The voices the key behind `designer` can use (free lookups, one per voice)."""
    return {voice_id for voice_id in voice_ids if await designer.has_voice(voice_id)}


async def move_voices_to_key(
    session: AsyncSession,
    owner_id: uuid.UUID,
    voices: Sequence[DesignedVoice],
    *,
    reachable: set[str],
    new_key_id: uuid.UUID | None,
    tts_providers: TtsProviders,
    reason: VoiceReplacementReason = VoiceReplacementReason.api_key_changed,
) -> tuple[int, list[Invalidation]]:
    """Rebind the reachable voices to `new_key_id`; release or replace the others (see
    the module docstring). Returns how many voices were replaced, and what became stale.
    The caller holds the user's lock and commits."""
    replaced = 0
    invalidations: list[Invalidation] = []
    for voice in voices:
        if voice.voice_id in reachable and new_key_id is not None:
            voice.api_key_id = new_key_id
        elif voice.status is DesignedVoiceStatus.candidate:
            set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now_utc())
        elif voice.status is DesignedVoiceStatus.in_use:
            count, stale = await replace_voice_everywhere(
                session, owner_id, voice.voice_id, tts_providers=tts_providers, reason=reason
            )
            replaced += count
            invalidations += stale
    await sync_designed_voices(session)
    return replaced, invalidations


async def replace_voice_everywhere(
    session: AsyncSession,
    owner_id: uuid.UUID,
    voice_id: str,
    *,
    tts_providers: TtsProviders,
    reason: VoiceReplacementReason = VoiceReplacementReason.api_key_changed,
) -> tuple[int, list[Invalidation]]:
    """Give every character and narrator of the user that speaks with `voice_id` a
    default voice, recording each change. Completed episodes and narration projects keep
    their audio (frozen); work in progress gets the usual voice-change invalidations."""
    replaced = 0
    invalidations: list[Invalidation] = []
    series_ids = await session.scalars(
        select(Series.id)
        .where(Series.owner_id == owner_id)
        .where(
            or_(
                Series.voice_name == voice_id,
                Series.id.in_(select(Character.series_id).where(Character.voice_name == voice_id)),
            )
        )
        .order_by(Series.id)
    )
    for series_id in list(series_ids):
        scope = await get_series_scope(session, series_id, for_update=True)
        series = scope.series
        for character in [item for item in series.characters if item.voice_name == voice_id]:
            new_voice = await default_voice(series, tts_providers)
            invalidations += apply_character_edit(
                scope,
                character,
                is_visual_changed=False,
                is_voice_changed=True,
                is_name_changed=False,
            )
            record_voice_replacement(
                session,
                reason=reason,
                previous_voice=voice_id,
                new_voice=new_voice,
                owner_id=owner_id,
                series_id=series.id,
                character_id=character.id,
                character_name=character.name,
            )
            character.voice_name = new_voice
            character.voice_design_prompt = None
            replaced += 1
        if series.voice_name == voice_id:
            new_voice = await default_voice(series, tts_providers)
            invalidations += apply_series_voice_change(scope, narrator_speech(scope))
            record_voice_replacement(
                session,
                reason=reason,
                previous_voice=voice_id,
                new_voice=new_voice,
                owner_id=owner_id,
                series_id=series.id,
            )
            series.voice_name = new_voice
            replaced += 1

    project_ids = await session.scalars(
        select(Project.id)
        .where(
            Project.owner_id == owner_id,
            Project.format == ProjectFormat.narration,
            Project.voice_name == voice_id,
        )
        .order_by(Project.id)
    )
    for project_id in list(project_ids):
        project = await get_project(session, project_id, for_update=True)
        settings = effective_settings(project)
        voices = await tts_providers.list_voices(settings.tts_provider, settings.language)
        (new_voice,) = pick_character_voices(["neutral"], voices, narrator_voice=voice_id)
        if project.stage is not ProjectStage.completed:
            invalidations += apply_voice_change(
                project, [scene.current_audio for scene in project.scenes]
            )
        record_voice_replacement(
            session,
            reason=reason,
            previous_voice=voice_id,
            new_voice=new_voice,
            owner_id=owner_id,
            project_id=project.id,
        )
        project.voice_name = new_voice
        replaced += 1
    return replaced, invalidations
