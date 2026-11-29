"""Switching a series or a narration project to another TTS provider (M28, CLAUDE.md §5).

The providers' voice IDs never overlap (Gemini names and `voice_...` IDs, ElevenLabs'
20-character IDs), so a switch gives everyone who speaks a voice of the new provider:
- the narrator: the voice the request names when the new provider has it; otherwise a
  default voice, recorded as a visible replacement;
- every character whose voice the new provider lacks: a default voice nobody in the series
  uses yet, each recorded as a visible voice replacement (`tts_provider_changed`).
The usual voice-change invalidations follow (episodes in progress; completed work is frozen),
and the characters' open voice suggestions and Voice Design candidates, which belong to the
old provider, are discarded or released. 409 while a voice suggestion or Voice Design job of
the series runs: it would finish with the old provider's voices.
"""

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import FeatureKey, JobType, TtsProviderName, VoiceReplacementReason
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import InvalidTransitionError
from app.providers.factory import is_platform_tts
from app.services import voice_suggestions
from app.services.designed_voices import release_candidates
from app.services.generation_access import check_can_use_platform_engines, check_feature
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.services.state_machine import (
    Invalidation,
    SeriesScope,
    apply_character_edit,
    apply_series_voice_change,
    apply_voice_change,
    lines_of_character,
)
from app.services.voice_replacements import record_voice_replacement
from app.services.voice_service import TtsProviders, pick_character_voices

REASON = VoiceReplacementReason.tts_provider_changed
# Jobs whose result is a voice of the series' provider.
_VOICE_JOB_TYPES = (JobType.suggest_voices, JobType.design_voice)


def check_can_choose(provider: TtsProviderName) -> None:
    """403 `engine_not_allowed` when a role that may not use the platform engines picks
    ElevenLabs (M28); Gemini is always allowed."""
    if is_platform_tts(provider):
        check_can_use_platform_engines()
        check_feature(FeatureKey.elevenlabs)


async def _narrator_voice(
    tts_providers: TtsProviders,
    provider: TtsProviderName,
    language: str,
    requested: str | None,
) -> str:
    """The voice the request names when the provider has it; otherwise its default."""
    if requested is not None and tts_providers.provider(provider).is_valid_voice(requested):
        tts_providers.check_voice(provider, requested)
        return requested
    voices = await tts_providers.list_voices(provider, language)
    (picked,) = pick_character_voices(["neutral"], voices, narrator_voice="")
    return picked


async def change_series_provider(
    session: AsyncSession,
    scope: SeriesScope,
    provider: TtsProviderName,
    *,
    narrator_voice: str | None,
    tts_providers: TtsProviders,
) -> tuple[list[Invalidation], list[str]]:
    """Move the series (locked in `scope`) to `provider`; does not commit. Returns the
    invalidations and the sample files of the discarded suggestions (removed after the
    commit)."""
    series = scope.series
    check_can_choose(provider)
    busy = await session.scalar(
        select(
            exists().where(
                Job.series_id == series.id,
                Job.job_type.in_(_VOICE_JOB_TYPES),
                Job.status.in_(ACTIVE_JOB_STATUSES),
            )
        )
    )
    if busy:
        raise InvalidTransitionError(
            "Voices are being suggested or designed for a character; wait until it finishes "
            "before switching the voice provider.",
            details={"series_id": str(series.id)},
        )
    tts_providers.check_available(provider)
    new_narrator = await _narrator_voice(tts_providers, provider, series.language, narrator_voice)
    invalidations = apply_series_voice_change(
        scope,
        {
            episode.id: [line.current_audio for line in lines_of_character(episode, None)]
            for episode in scope.episodes
        },
    )
    if narrator_voice != new_narrator:
        record_voice_replacement(
            session,
            reason=REASON,
            previous_voice=series.voice_name,
            new_voice=new_narrator,
            owner_id=series.owner_id,
            series_id=series.id,
        )
    speaker = tts_providers.provider(provider)
    replaced = [item for item in series.characters if not speaker.is_valid_voice(item.voice_name)]
    voices = await tts_providers.list_voices(provider, series.language) if replaced else []
    new_voices = pick_character_voices(
        ["neutral"] * len(replaced), voices, narrator_voice=new_narrator
    )
    discarded: list[str] = []
    for character, new_voice in zip(replaced, new_voices, strict=True):
        invalidations += apply_character_edit(
            scope,
            character,
            is_visual_changed=False,
            is_voice_changed=True,
            is_name_changed=False,
        )
        record_voice_replacement(
            session,
            reason=REASON,
            previous_voice=character.voice_name,
            new_voice=new_voice,
            owner_id=series.owner_id,
            series_id=series.id,
            character_id=character.id,
            character_name=character.name,
        )
        character.voice_name = new_voice
        character.voice_design_prompt = None
    for character in series.characters:
        discarded += await voice_suggestions.discard_open_suggestions(session, character.id)
    await release_candidates(session, series_id=series.id)
    series.tts_provider = provider
    series.voice_name = new_narrator
    return invalidations, discarded


async def change_project_provider(
    project: Project,
    provider: TtsProviderName,
    *,
    narrator_voice: str | None,
    tts_providers: TtsProviders,
    session: AsyncSession,
) -> list[Invalidation]:
    """Move a narration project (locked) to `provider`; does not commit. Its audio goes to
    draft, as with any narrator voice change."""
    check_can_choose(provider)
    tts_providers.check_available(provider)
    if project.language is None:
        raise ValueError(f"Project {project.id} is not a narration project.")
    new_narrator = await _narrator_voice(tts_providers, provider, project.language, narrator_voice)
    invalidations = apply_voice_change(project, [scene.current_audio for scene in project.scenes])
    if narrator_voice != new_narrator and project.voice_name is not None:
        record_voice_replacement(
            session,
            reason=REASON,
            previous_voice=project.voice_name,
            new_voice=new_narrator,
            owner_id=project.owner_id,
            project_id=project.id,
        )
    project.tts_provider = provider
    project.voice_name = new_narrator
    return invalidations
