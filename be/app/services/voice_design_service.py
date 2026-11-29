"""Voice Design (CLAUDE.md §8): candidates, "Use this voice", "Discard", and cleanup.

Designing a voice creates a **candidate**: a stored voice on Google with a spoken sample,
recorded in `designed_voices` before anything else so it is never lost track of. The user
listens and either uses it (it becomes the character's voice, with the usual invalidations)
or discards it (released at once). A character has at most `MAX_OPEN_CANDIDATES` open
candidates; unused ones older than `VOICE_CANDIDATE_MAX_AGE_DAYS` are released by the
sweep. The sweep deletes released voices on Google, one short transaction per voice.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    DesignedVoiceStatus,
    JobStatus,
    JobType,
    TtsProviderName,
    VoiceSuggestionStatus,
)
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.job import Job
from app.db.models.series import Series
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import (
    EngineNotConfiguredError,
    InvalidTransitionError,
    NotFoundError,
    ProviderError,
)
from app.providers.base import TtsProvider, VoiceDesigner
from app.providers.factory import MISSING_KEY_REASON
from app.services import voice_suggestions
from app.services.api_key_service import destroy_retired_keys
from app.services.character_service import default_preview_text
from app.services.designed_voices import now_utc, sync_designed_voices
from app.services.job_service import create_job
from app.services.project_loading import get_character
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    Invalidation,
    SeriesScope,
    apply_character_edit,
    set_designed_voice_status,
    set_voice_suggestion_status,
)
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, designed_voice_sample_path

logger = logging.getLogger(__name__)

MAX_OPEN_CANDIDATES = 3
_ACTIVE_JOB_STATUSES = (JobStatus.queued, JobStatus.running)
# Every status that still has a voice stored on Google.
_STORED_STATUSES = (
    DesignedVoiceStatus.candidate,
    DesignedVoiceStatus.in_use,
    DesignedVoiceStatus.released,
)


@dataclass(frozen=True)
class VoiceDesignLimits:
    max_stored_voices: int
    candidate_max_age_days: int


# --- Queueing ---------------------------------------------------------------------------


def default_design_prompt(character: Character) -> str:
    """A description built from the character when the user gives none."""
    parts = [f"The voice of {character.name.strip()}."]
    if character.personality.strip():
        parts.append(f"Personality: {character.personality.strip()}")
    if character.visual_description.strip():
        parts.append(f"Looks like: {character.visual_description.strip()}")
    return " ".join(parts)


async def open_candidates(session: AsyncSession, character_id: uuid.UUID) -> list[DesignedVoice]:
    """The character's candidates waiting for "Use this voice" or "Discard", oldest first."""
    return list(
        await session.scalars(
            select(DesignedVoice)
            .where(
                DesignedVoice.character_id == character_id,
                DesignedVoice.status == DesignedVoiceStatus.candidate,
            )
            .order_by(DesignedVoice.created_at)
        )
    )


async def active_design_jobs(session: AsyncSession, character_id: uuid.UUID) -> list[Job]:
    return list(
        await session.scalars(
            select(Job).where(
                Job.job_type == JobType.design_voice,
                Job.target_id == character_id,
                Job.status.in_(_ACTIVE_JOB_STATUSES),
            )
        )
    )


async def stored_voice_count(session: AsyncSession) -> int:
    """Voices of the app stored on Google now (the Google project quota is app-wide)."""
    count = await session.scalar(
        select(func.count())
        .select_from(DesignedVoice)
        .where(DesignedVoice.status.in_(_STORED_STATUSES))
    )
    return count or 0


def check_voice_design_available(
    series: Series, *, designer_unavailable_reason: str | None, tts_providers: TtsProviders
) -> None:
    """409 unless the series speaks with Gemini TTS and Voice Design is configured."""
    if series.tts_provider is not TtsProviderName.gemini:
        raise InvalidTransitionError(
            "Voice Design needs the series' voice provider to be Gemini TTS.",
            details={"reason": "series_provider_not_gemini"},
        )
    if designer_unavailable_reason == MISSING_KEY_REASON:
        raise EngineNotConfiguredError(
            MISSING_KEY_REASON, {"reason": "engine_not_configured", "job_type": "design_voice"}
        )
    if designer_unavailable_reason is not None:
        raise InvalidTransitionError(
            f"Voice Design is not available: {designer_unavailable_reason}",
            details={"reason": designer_unavailable_reason},
        )
    tts_providers.check_available(TtsProviderName.gemini)


async def check_can_design(
    session: AsyncSession,
    series: Series,
    character: Character,
    *,
    designer_unavailable_reason: str | None,
    tts_providers: TtsProviders,
    limits: VoiceDesignLimits,
) -> None:
    """409 unless a new candidate can be designed for the character now: Voice Design is
    available, no design of the character is queued or running, it has fewer than
    `MAX_OPEN_CANDIDATES` open candidates, and the app is below the stored-voice limit."""
    check_voice_design_available(
        series,
        designer_unavailable_reason=designer_unavailable_reason,
        tts_providers=tts_providers,
    )
    if await active_design_jobs(session, character.id):
        raise InvalidTransitionError(
            "A voice is being designed for this character; wait until it finishes.",
            details={"character_id": str(character.id)},
        )
    candidates = await open_candidates(session, character.id)
    if len(candidates) >= MAX_OPEN_CANDIDATES:
        raise InvalidTransitionError(
            f"{character.name} has {MAX_OPEN_CANDIDATES} designed voices waiting; use or "
            "discard one first.",
            details={"character_id": str(character.id), "limit": MAX_OPEN_CANDIDATES},
        )
    stored = await stored_voice_count(session)
    if stored >= limits.max_stored_voices:
        raise InvalidTransitionError(
            f"The app has {stored} of {limits.max_stored_voices} designed voices stored on "
            "Google; discard unused ones and wait for them to be deleted.",
            details={"stored": stored, "limit": limits.max_stored_voices},
        )


def design_job(
    session: AsyncSession,
    series: Series,
    character: Character,
    *,
    prompt: str,
    sample_text: str,
    suggestion_job_id: uuid.UUID | None = None,
) -> Job:
    """Add a `design_voice` job to the session (the caller has checked `check_can_design`).
    `suggestion_job_id`: the suggestion round that asked for it."""
    payload = {"prompt": prompt, "sample_text": sample_text}
    if suggestion_job_id is not None:
        payload["suggestion_job_id"] = str(suggestion_job_id)
    return create_job(
        session, series, JobType.design_voice, target_id=character.id, payload=payload
    )


async def queue_design(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    *,
    prompt: str | None,
    designer_unavailable_reason: str | None,
    tts_providers: TtsProviders,
    limits: VoiceDesignLimits,
    estimator: CostEstimator = FREE,
) -> Job:
    """Queue a `design_voice` job for a new candidate; commits. `scope` must be locked.

    409 unless Voice Design is available for the series, while a design job of the
    character is queued or running, when it already has `MAX_OPEN_CANDIDATES` open
    candidates, or when the app has the maximum of stored voices.
    """
    series = scope.series
    await check_can_design(
        session,
        series,
        character,
        designer_unavailable_reason=designer_unavailable_reason,
        tts_providers=tts_providers,
        limits=limits,
    )
    job = design_job(
        session,
        series,
        character,
        prompt=(prompt or "").strip() or default_design_prompt(character),
        sample_text=default_preview_text(series, character),
    )
    await reserve(session, series, [job], estimator)
    await session.commit()
    return job


# --- The design job -----------------------------------------------------------------------


async def design_candidate(
    session: AsyncSession,
    job: Job,
    *,
    designer: VoiceDesigner,
    tts_provider: TtsProvider,
    storage: LocalStorage,
    api_key_id: uuid.UUID | None = None,
) -> DesignedVoice | None:
    """Run a `design_voice` job: create the voice, record it at once (own transaction),
    then speak and save its sample. The voice records the user's key that made it
    (`api_key_id`, M22): it lives in that key's Google project and is deleted with it.
    Returns the candidate, or None if the character is gone (a voice created meanwhile is
    released).

    A rerun after a crash reuses the voice this job already recorded, never creating a
    second one. If the sample fails, the voice is released and the error propagates (the
    job fails with it).
    """
    series_id, character_id = job.series_id, job.target_id
    if series_id is None or character_id is None:
        raise ValueError(f"Job {job.id} has no series or character.")
    voice = await session.scalar(select(DesignedVoice).where(DesignedVoice.job_id == job.id))
    if voice is None:
        if await session.get(Character, character_id) is None:
            return None
        await session.commit()
        voice_id = await designer.create_voice(prompt=str(job.payload["prompt"]))
        voice = DesignedVoice(
            owner_id=job.owner_id,
            voice_id=voice_id,
            series_id=series_id,
            character_id=character_id,
            prompt=str(job.payload["prompt"]),
            job_id=job.id,
            api_key_id=api_key_id,
        )
        session.add(voice)
        # Recorded before anything else: a crash from here on never loses the voice.
        await session.commit()
        logger.info("Designed voice %s recorded", voice_id)
    if voice.status is not DesignedVoiceStatus.candidate:
        return voice
    if voice.sample_path is not None:
        return voice

    try:
        audio = await tts_provider.synthesize(
            text=str(job.payload["sample_text"]), voice=voice.voice_id
        )
    except ProviderError:
        await release(session, voice)
        raise
    relative_path = designed_voice_sample_path(series_id, voice.id)
    await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, audio.audio_mp3)
    voice.sample_path = relative_path
    if await session.get(Character, character_id, populate_existing=True) is None:
        await release(session, voice)
        return None
    round_job_id = job.payload.get("suggestion_job_id")
    if round_job_id is not None and await is_round_closed_by_pick(
        session, uuid.UUID(str(round_job_id))
    ):
        # The user picked a voice before this candidate was ready: its round is closed.
        await release(session, voice)
    return voice


async def release(session: AsyncSession, voice: DesignedVoice) -> None:
    """Release a candidate at once (its own commit), so the sweep deletes it on Google."""
    set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now_utc())
    await session.commit()


# --- Candidates -----------------------------------------------------------------------------


async def _candidate(
    session: AsyncSession, character: Character, candidate_id: uuid.UUID
) -> DesignedVoice:
    voice = await session.get(DesignedVoice, candidate_id, populate_existing=True)
    if voice is None or voice.character_id != character.id:
        raise NotFoundError(
            "No designed voice with this id for the character.",
            {"character_id": str(character.id), "candidate_id": str(candidate_id)},
        )
    if voice.status is not DesignedVoiceStatus.candidate:
        raise InvalidTransitionError(
            "This designed voice is no longer a candidate.",
            details={"candidate_id": str(candidate_id), "status": voice.status.value},
        )
    return voice


async def list_candidates(session: AsyncSession, character_id: uuid.UUID) -> list[DesignedVoice]:
    _, character = await get_character(session, character_id)
    return await open_candidates(session, character.id)


async def use_candidate(
    session: AsyncSession,
    character_id: uuid.UUID,
    candidate_id: uuid.UUID,
    *,
    tts_providers: TtsProviders,
    storage: LocalStorage,
) -> list[Invalidation]:
    """Make a candidate the character's voice; commits. The usual invalidations of a voice
    change apply (its line audio in episodes in progress goes to draft); its previous
    designed voice is released if nobody else uses it. The open suggestion round is closed
    (`close_suggestion_round`); candidates designed separately stay open."""
    scope, character = await get_character(session, character_id, for_update=True)
    voice = await _candidate(session, character, candidate_id)
    if voice.sample_path is None:
        raise InvalidTransitionError(
            "This designed voice has no sample yet; wait until it is ready.",
            details={"candidate_id": str(candidate_id)},
        )
    if scope.series.tts_provider is not TtsProviderName.gemini:
        # M28: a designed voice is a Gemini voice; the series now speaks with another provider.
        raise InvalidTransitionError(
            "This designed voice is a Gemini voice, and the series now uses another voice "
            "provider.",
            details={"candidate_id": str(candidate_id), "reason": "provider_changed"},
        )
    tts_providers.check_voice(scope.series.tts_provider, voice.voice_id)
    invalidations = apply_character_edit(
        scope,
        character,
        is_visual_changed=False,
        is_voice_changed=character.voice_name != voice.voice_id,
        is_name_changed=False,
    )
    character.voice_name = voice.voice_id
    character.voice_design_prompt = voice.prompt
    discarded_samples = await close_suggestion_round(session, character.id, keep_candidate=voice)
    await sync_designed_voices(session)
    await session.commit()
    await voice_suggestions.remove_samples(storage, discarded_samples)
    return invalidations


async def close_suggestion_round(
    session: AsyncSession,
    character_id: uuid.UUID,
    *,
    keep_suggestion: VoiceSuggestion | None = None,
    keep_candidate: DesignedVoice | None = None,
) -> list[str]:
    """The user picked a voice: close the character's open suggestion round. Its open
    suggestions (but `keep_suggestion`) are discarded, and the Voice Design candidate that
    round asked for (unless it is `keep_candidate`) is released. Candidates designed
    separately with "Design a voice" stay open. Does not commit; returns the discarded
    samples' paths, to remove once the change is committed."""
    suggestions = list(
        await session.scalars(
            select(VoiceSuggestion).where(
                VoiceSuggestion.character_id == character_id,
                VoiceSuggestion.status == VoiceSuggestionStatus.open,
            )
        )
    )
    paths: list[str] = []
    for suggestion in suggestions:
        if suggestion is keep_suggestion:
            continue
        set_voice_suggestion_status(suggestion, VoiceSuggestionStatus.discarded)
        paths.append(suggestion.sample_path)
    round_job_ids = {suggestion.job_id for suggestion in suggestions}
    if keep_suggestion is not None:
        round_job_ids.add(keep_suggestion.job_id)
    for round_job_id in round_job_ids:
        round_job = await session.get(Job, round_job_id)
        if round_job is None:
            continue
        # A candidate still being designed is released when it is ready (see
        # `design_candidate`).
        round_job.result = {**(round_job.result or {}), ROUND_CLOSED_BY_PICK: True}
        candidate = await round_candidate(session, round_job)
        if candidate is not None and candidate is not keep_candidate:
            set_designed_voice_status(candidate, DesignedVoiceStatus.released, now=now_utc())
    return paths


# Set in a suggest_voices job's result once the user picked a voice while its round was open.
ROUND_CLOSED_BY_PICK = "is_closed_by_pick"


async def round_candidate(session: AsyncSession, round_job: Job) -> DesignedVoice | None:
    """The open candidate a suggestion round asked Voice Design for, if any."""
    design_job_id = (round_job.result or {}).get("design_job_id")
    if design_job_id is None:
        return None
    return await session.scalar(
        select(DesignedVoice).where(
            DesignedVoice.job_id == uuid.UUID(str(design_job_id)),
            DesignedVoice.status == DesignedVoiceStatus.candidate,
        )
    )


async def is_round_closed_by_pick(session: AsyncSession, suggestion_job_id: uuid.UUID) -> bool:
    """Whether the user picked a voice while this suggestion round was open."""
    round_job = await session.get(Job, suggestion_job_id, populate_existing=True)
    return bool(round_job is not None and (round_job.result or {}).get(ROUND_CLOSED_BY_PICK))


async def discard_candidate(
    session: AsyncSession, character_id: uuid.UUID, candidate_id: uuid.UUID
) -> None:
    """Release a candidate at once; the sweep deletes it on Google."""
    _, character = await get_character(session, character_id, for_update=True)
    voice = await _candidate(session, character, candidate_id)
    await release(session, voice)


async def get_candidate_sample_path(
    session: AsyncSession, character_id: uuid.UUID, candidate_id: uuid.UUID
) -> str:
    _, character = await get_character(session, character_id)
    voice = await _candidate(session, character, candidate_id)
    if voice.sample_path is None:
        raise NotFoundError("The sample is not ready yet.", {"candidate_id": str(candidate_id)})
    return voice.sample_path


# --- Cleanup ------------------------------------------------------------------------------


async def expire_candidates(session: AsyncSession, *, now: datetime, max_age_days: int) -> int:
    """Release candidates nobody used within `max_age_days`; does not commit."""
    cutoff = now - timedelta(days=max_age_days)
    expired = list(
        await session.scalars(
            select(DesignedVoice)
            .where(
                DesignedVoice.status == DesignedVoiceStatus.candidate,
                DesignedVoice.created_at < cutoff,
            )
            .with_for_update(skip_locked=True)
        )
    )
    for voice in expired:
        set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now)
    return len(expired)


def deletion_delay(attempts: int, *, base_delay_seconds: float) -> timedelta:
    """Backoff before the next deletion attempt after `attempts` failed ones."""
    return timedelta(seconds=base_delay_seconds * 2 ** max(attempts - 1, 0))


async def voices_due_for_deletion(
    session: AsyncSession, *, now: datetime, max_attempts: int, base_delay_seconds: float
) -> list[DesignedVoice]:
    released = await session.scalars(
        select(DesignedVoice)
        .where(
            DesignedVoice.status == DesignedVoiceStatus.released,
            DesignedVoice.delete_attempts < max_attempts,
        )
        .order_by(DesignedVoice.released_at)
    )
    return [
        voice
        for voice in released
        if voice.last_delete_attempt_at is None
        or voice.last_delete_attempt_at
        + deletion_delay(voice.delete_attempts, base_delay_seconds=base_delay_seconds)
        <= now
    ]


# The designer to delete a voice with, from the key that made it (M22): the voice lives in
# that key's Google project. None is the server's development key (older voices).
DesignerLookup = Callable[[AsyncSession, uuid.UUID | None], Awaitable[VoiceDesigner]]


async def sweep_designed_voices(
    sessionmaker: async_sessionmaker[AsyncSession],
    designer_for: DesignerLookup,
    *,
    max_attempts: int,
    candidate_max_age_days: int,
    base_delay_seconds: float,
    now: Callable[[], datetime] = now_utc,
) -> int:
    """One cleanup pass: release expired candidates, then delete released voices on
    Google with the key that made each (`designer_for`), each in a short transaction after
    its call; finally destroy retiring keys whose voices are all gone. Only voices in
    `designed_voices` are ever deleted. Returns how many were deleted."""
    async with sessionmaker() as session:
        expired = await expire_candidates(session, now=now(), max_age_days=candidate_max_age_days)
        await session.commit()
        if expired:
            logger.info("Released %d unused designed voice candidate(s)", expired)
        due = [
            (voice.id, voice.voice_id, voice.api_key_id)
            for voice in await voices_due_for_deletion(
                session, now=now(), max_attempts=max_attempts, base_delay_seconds=base_delay_seconds
            )
        ]
    deleted = 0
    for row_id, voice_id, api_key_id in due:
        error: ProviderError | None = None
        try:
            async with sessionmaker() as session:
                designer = await designer_for(session, api_key_id)
            await designer.delete_voice(voice_id)
        except ProviderError as provider_error:
            error = provider_error
        async with sessionmaker() as session:
            voice = await session.get(DesignedVoice, row_id, with_for_update=True)
            if voice is None or voice.status is not DesignedVoiceStatus.released:
                continue
            if error is None:
                set_designed_voice_status(voice, DesignedVoiceStatus.deleted, now=now())
                voice.error_message = None
                deleted += 1
            else:
                voice.delete_attempts += 1
                voice.last_delete_attempt_at = now()
                voice.error_message = error.message
                if voice.delete_attempts >= max_attempts:
                    logger.warning(
                        "Designed voice %s could not be deleted after %d attempts; delete it "
                        "by hand: %s",
                        voice_id,
                        voice.delete_attempts,
                        error.message,
                    )
            await session.commit()
    async with sessionmaker() as session:
        destroyed = await destroy_retired_keys(session)
        await session.commit()
    if destroyed:
        logger.info("Destroyed %d retired Gemini key(s) with no voices left", destroyed)
    return deleted
