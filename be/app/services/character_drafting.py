"""Characters from a name, and voice suggestions with spoken samples (§5, §8, M16).

A draft is the result of a `draft_character` job; nothing is created until the user saves
it with the normal character creation. Voice suggestions are made by a `suggest_voices`
job: the text provider ranks the prebuilt voices and writes one in-character line, each
suggested voice speaks it, and the samples become open `VoiceSuggestion` rows. The user
picks one (the usual voice change) or a Voice Design candidate; the rest are discarded.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobStatus, JobType, TtsProviderName, VoiceSuggestionStatus
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.series import Series
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import InvalidTransitionError, NotFoundError
from app.providers.base import (
    MAX_CHARACTERS_PER_SERIES,
    CastMember,
    CharacterBrief,
    CharacterDraft,
    SynthesizedAudio,
    TextProvider,
    Voice,
    VoiceProfile,
    VoiceSuggestions,
)
from app.providers.factory import is_platform_tts
from app.providers.gemini_voices import PREBUILT_VOICES, VOICE_TRAITS
from app.services import voice_design_service, voice_suggestions
from app.services.character_service import check_room
from app.services.designed_voices import sync_designed_voices
from app.services.job_service import create_job
from app.services.project_loading import get_character, get_series
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    Invalidation,
    SeriesScope,
    apply_character_edit,
    set_voice_suggestion_status,
)
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, voice_suggestion_sample_path

logger = logging.getLogger(__name__)

_ACTIVE_JOB_STATUSES = (JobStatus.queued, JobStatus.running)


@dataclass(frozen=True)
class SuggestionLimits:
    count: int
    sample_max_chars: int


# --- Character from a name -------------------------------------------------------------------


async def queue_draft(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    phrase: str,
    estimator: CostEstimator = FREE,
    library_max_characters: int = MAX_CHARACTERS_PER_SERIES,
) -> Job:
    """Queue a `draft_character` job; commits. 409 when the series (M29: or the library) is
    full (the draft could not be saved)."""
    series = await get_series(session, series_id, for_update=True)
    check_room(series, library_max_characters)
    job = create_job(
        session, series, JobType.draft_character, payload={"phrase": " ".join(phrase.split())}
    )
    await reserve(session, series, [job], estimator)
    await session.commit()
    return job


def _cast_members(characters: Sequence[Character]) -> list[CastMember]:
    return [
        CastMember(
            name=character.name,
            personality=character.personality,
            visual_description=character.visual_description,
        )
        for character in characters
    ]


async def produce_draft(
    session: AsyncSession, job: Job, *, text_provider: TextProvider
) -> CharacterDraft:
    """The provider call of a `draft_character` job; ends the read transaction first."""
    if job.series_id is None:
        raise ValueError(f"Job {job.id} has no series.")
    series = await get_series(session, job.series_id)
    language, world, tone = series.language, series.world_description, series.tone
    audience, style_prompt = series.target_audience, series.style_prompt
    existing = _cast_members(series.characters)
    await session.commit()
    return await text_provider.draft_character(
        phrase=str(job.payload["phrase"]),
        language=language,
        world_description=world,
        tone=tone,
        target_audience=audience,
        style_prompt=style_prompt,
        existing=existing,
    )


# --- Voice suggestions -------------------------------------------------------------------------


def used_voices(series: Series, character: Character) -> set[str]:
    """The voices the narrator and the series' other characters speak with."""
    return {series.voice_name} | {
        item.voice_name for item in series.characters if item.id != character.id
    }


def voice_profiles(
    provider: TtsProviderName, used: set[str], voices: Sequence[Voice] = ()
) -> list[VoiceProfile]:
    """The voices the ranker chooses from, marked used when someone in the series speaks
    with one: every prebuilt Gemini voice in name order with our traits, or (M28,
    ElevenLabs) the account's `voices` by their ID and labels."""
    if provider is TtsProviderName.elevenlabs:
        return [
            VoiceProfile(
                name=voice.short_name,
                description=voice.friendly_name,
                gender=voice.gender or "unknown gender",
                tone=voice.description or "no description",
                is_used=voice.short_name in used,
            )
            for voice in voices
        ]
    return [
        VoiceProfile(
            name=name,
            description=PREBUILT_VOICES[name],
            gender=VOICE_TRAITS[name].gender,
            tone=VOICE_TRAITS[name].tone,
            is_used=name in used,
        )
        for name in sorted(PREBUILT_VOICES)
    ]


async def open_suggestions(session: AsyncSession, character_id: uuid.UUID) -> list[VoiceSuggestion]:
    """The character's open suggestions, best first."""
    return list(
        await session.scalars(
            select(VoiceSuggestion)
            .where(
                VoiceSuggestion.character_id == character_id,
                VoiceSuggestion.status == VoiceSuggestionStatus.open,
            )
            .order_by(VoiceSuggestion.rank)
        )
    )


async def list_suggestions(session: AsyncSession, character_id: uuid.UUID) -> list[VoiceSuggestion]:
    _, character = await get_character(session, character_id)
    return await open_suggestions(session, character.id)


async def _has_active_suggestion_job(session: AsyncSession, character_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(
                    Job.job_type == JobType.suggest_voices,
                    Job.target_id == character_id,
                    Job.status.in_(_ACTIVE_JOB_STATUSES),
                )
            )
        )
    )


async def queue_suggestions(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    *,
    include_designed_voice: bool,
    tts_providers: TtsProviders,
    designer_unavailable_reason: str | None,
    design_limits: voice_design_service.VoiceDesignLimits,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
    count: int = 3,
) -> Job:
    """Queue a `suggest_voices` job; commits. `scope` must be locked.

    409 while the series' TTS provider is unavailable, while suggestions for the character
    are being made, and (with `include_designed_voice`) when a Voice Design candidate could
    not be made now (Gemini series only). The character's previous open suggestions are
    discarded. M28: an ElevenLabs series' job is a platform job (its samples are paid by the
    platform; the ranking still needs the user's key).
    """
    provider = scope.series.tts_provider
    tts_providers.check_available(provider)
    if await _has_active_suggestion_job(session, character.id):
        raise InvalidTransitionError(
            "Voices are being suggested for this character; wait until it finishes.",
            details={"character_id": str(character.id)},
        )
    if include_designed_voice:
        await voice_design_service.check_can_design(
            session,
            scope.series,
            character,
            designer_unavailable_reason=designer_unavailable_reason,
            tts_providers=tts_providers,
            limits=design_limits,
        )
    discarded = await voice_suggestions.discard_open_suggestions(session, character.id)
    job = create_job(
        session,
        scope.series,
        JobType.suggest_voices,
        target_id=character.id,
        payload={
            "include_designed_voice": include_designed_voice,
            "count": count,
            "tts_provider": provider.value,
        },
        platform_engine=is_platform_tts(provider),
    )
    await reserve(session, scope.series, [job], estimator)
    await session.commit()
    await voice_suggestions.remove_samples(storage, discarded)
    return job


@dataclass(frozen=True)
class ProducedSuggestions:
    answer: VoiceSuggestions
    samples: list[SynthesizedAudio]


async def produce_suggestions(
    session: AsyncSession,
    job: Job,
    *,
    text_provider: TextProvider,
    tts_providers: TtsProviders,
    limits: SuggestionLimits,
) -> ProducedSuggestions | None:
    """The provider calls of a `suggest_voices` job: rank the series provider's voices,
    then speak the line with each (the character's voice style as it is now). Ends the
    read transaction first.
    None when there is nothing to do: the character is gone, or this job already saved its
    suggestions (a rerun). A failed sample fails the job; nothing of the batch is kept."""
    if job.series_id is None or job.target_id is None:
        raise ValueError(f"Job {job.id} has no series or character.")
    series = await get_series(session, job.series_id)
    character = next((item for item in series.characters if item.id == job.target_id), None)
    already_saved = await session.scalar(select(exists().where(VoiceSuggestion.job_id == job.id)))
    if character is None or already_saved:
        return None
    brief = CharacterBrief(
        name=character.name,
        personality=character.personality,
        visual_description=character.visual_description,
        voice_style=character.voice_style,
    )
    provider = series.tts_provider
    used = used_voices(series, character)
    language, tone, audience = series.language, series.tone, series.target_audience
    await session.commit()
    voices = (
        await tts_providers.list_voices(provider, language)
        if provider is TtsProviderName.elevenlabs
        else []
    )
    profiles = voice_profiles(provider, used, voices)
    tts_provider = tts_providers.provider(provider)

    answer = await text_provider.suggest_voices(
        character=brief,
        language=language,
        tone=tone,
        target_audience=audience,
        voices=profiles,
        count=limits.count,
        sample_max_chars=limits.sample_max_chars,
    )
    samples = [
        await tts_provider.synthesize(
            text=answer.sample_text,
            voice=suggestion.voice_name,
            style=brief.voice_style.strip() or None,
        )
        for suggestion in answer.suggestions
    ]
    return ProducedSuggestions(answer=answer, samples=samples)


def suggestion_id(job_id: uuid.UUID, rank: int) -> uuid.UUID:
    """Stable per job and rank: a rerun after a crash writes the same sample path."""
    return uuid.uuid5(job_id, str(rank))


async def save_suggestions(
    session: AsyncSession,
    job: Job,
    produced: ProducedSuggestions,
    *,
    storage: LocalStorage,
    tts_providers: TtsProviders,
    designer_unavailable_reason: str | None,
    design_limits: voice_design_service.VoiceDesignLimits,
) -> None:
    """Save the samples as open suggestions (the runner commits). With
    `include_designed_voice`, also queue a Voice Design candidate speaking the same line
    when one can be made now; otherwise `job.result` says why not."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no character.")
    try:
        scope, character = await get_character(session, job.target_id, for_update=True)
    except NotFoundError:
        return
    series = scope.series
    for rank, (item, audio) in enumerate(
        zip(produced.answer.suggestions, produced.samples, strict=True), start=1
    ):
        row_id = suggestion_id(job.id, rank)
        relative_path = voice_suggestion_sample_path(series.id, character.id, row_id)
        await storage.remove_orphan_file(relative_path)
        await storage.write_bytes(relative_path, audio.audio_mp3)
        session.add(
            VoiceSuggestion(
                id=row_id,
                character_id=character.id,
                job_id=job.id,
                voice_name=item.voice_name,
                rank=rank,
                reason=item.reason.strip(),
                sample_text=produced.answer.sample_text.strip(),
                sample_path=relative_path,
            )
        )
    if not job.payload.get("include_designed_voice"):
        return
    try:
        await voice_design_service.check_can_design(
            session,
            series,
            character,
            designer_unavailable_reason=designer_unavailable_reason,
            tts_providers=tts_providers,
            limits=design_limits,
        )
    except InvalidTransitionError as error:
        logger.warning("No Voice Design candidate for %s: %s", character.id, error.message)
        job.result = {"designed_voice_skipped": error.message}
        return
    design = voice_design_service.design_job(
        session,
        series,
        character,
        prompt=voice_design_service.default_design_prompt(character),
        sample_text=produced.answer.sample_text.strip(),
        suggestion_job_id=job.id,
    )
    await session.flush()
    job.result = {"design_job_id": str(design.id)}


async def use_suggestion(
    session: AsyncSession,
    character_id: uuid.UUID,
    suggestion_id_: uuid.UUID,
    *,
    tts_providers: TtsProviders,
    storage: LocalStorage,
) -> list[Invalidation]:
    """Make a suggested voice the character's voice; commits. The usual invalidations of a
    voice change apply; a voice picked this way has no design prompt. The round is closed:
    its other suggestions are discarded and the candidate it asked Voice Design for is
    released; candidates designed separately stay open."""
    scope, character = await get_character(session, character_id, for_update=True)
    suggestion = await session.get(VoiceSuggestion, suggestion_id_, populate_existing=True)
    if suggestion is None or suggestion.character_id != character.id:
        raise NotFoundError(
            "No voice suggestion with this id for the character.",
            {"character_id": str(character.id), "suggestion_id": str(suggestion_id_)},
        )
    if suggestion.status is not VoiceSuggestionStatus.open:
        raise InvalidTransitionError(
            "This voice suggestion is no longer open.",
            details={"suggestion_id": str(suggestion.id), "status": suggestion.status.value},
        )
    tts_providers.check_voice(scope.series.tts_provider, suggestion.voice_name)
    invalidations = apply_character_edit(
        scope,
        character,
        is_visual_changed=False,
        is_voice_changed=character.voice_name != suggestion.voice_name,
        is_name_changed=False,
    )
    character.voice_name = suggestion.voice_name
    character.voice_design_prompt = None
    set_voice_suggestion_status(suggestion, VoiceSuggestionStatus.used)
    discarded = await voice_design_service.close_suggestion_round(
        session, character.id, keep_suggestion=suggestion
    )
    await sync_designed_voices(session)
    await session.commit()
    await voice_suggestions.remove_samples(storage, discarded)
    return invalidations


async def get_suggestion_sample_path(
    session: AsyncSession, character_id: uuid.UUID, suggestion_id_: uuid.UUID
) -> str:
    """The sample of an open suggestion of the character (404 otherwise)."""
    _, character = await get_character(session, character_id)
    suggestion = await session.get(VoiceSuggestion, suggestion_id_)
    if (
        suggestion is None
        or suggestion.character_id != character.id
        or suggestion.status is not VoiceSuggestionStatus.open
    ):
        raise NotFoundError(
            "No open voice suggestion with this id for the character.",
            {"character_id": str(character.id), "suggestion_id": str(suggestion_id_)},
        )
    return suggestion.sample_path
