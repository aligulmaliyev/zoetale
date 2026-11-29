"""Voice samples: every prebuilt voice speaking one short sentence, so a user can hear the
voices before choosing one (CLAUDE.md §8 "Voice samples").

A sample is made once per user, TTS engine, and sample language by a `sample_voice` job (a
short paid TTS call with the user's key) and kept in the user's folder; later listens play
the stored file. Samples belong to no project or series and change nothing.
"""

import re
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import JobType
from app.db.models.job import Job
from app.errors import InvalidInputError, NotFoundError
from app.providers.base import SynthesizedAudio, TtsProvider
from app.providers.gemini_voices import PREBUILT_VOICES
from app.providers.placeholder_text import primary_language
from app.services.job_service import ACTIVE_JOB_STATUSES, create_account_job
from app.storage.local import LocalStorage, voice_sample_path

# The sentence each voice speaks, by the primary subtag of the language (English otherwise).
SAMPLE_TEXTS: dict[str, str] = {
    "en": "Hi! This is how I would tell your story.",
    "az": "Salam! Hekayənizi mən belə danışardım.",
    "ru": "Привет! Вот так я расскажу вашу историю.",
    "tr": "Merhaba! Hikâyenizi ben böyle anlatırdım.",
}
_UNSAFE_ENGINE_CHARACTERS = re.compile(r"[^a-z0-9.-]+")


@dataclass(frozen=True)
class SampleRequest:
    """A stored sample's URL, or the job that is making it."""

    sample_url: str | None
    job: Job | None


def sample_language(language: str) -> str:
    """The language of the sample sentence: a primary subtag with a text, else English."""
    primary = primary_language(language)
    return primary if primary in SAMPLE_TEXTS else "en"


def engine_key(settings: Settings) -> str:
    """Which engine speaks the samples (a placeholder's silence is never kept as Gemini's)."""
    if settings.tts_provider == "placeholder":
        return "placeholder"
    return _UNSAFE_ENGINE_CHARACTERS.sub("-", settings.gemini_tts_model.lower()) or "gemini"


def sample_url(voice: str, language: str, engine: str) -> str:
    """Relative to the API base; the engine in the query keeps an old engine's file out of
    the browser cache."""
    return f"/voice-samples/{voice}/file?language={language}&v={engine}"


def _check_voice(voice: str) -> None:
    if voice not in PREBUILT_VOICES:
        raise InvalidInputError(
            "Only prebuilt voices have samples; a designed voice has its own.",
            {"voice_name": voice},
        )


async def stored_sample_urls(
    storage: LocalStorage, owner_id: uuid.UUID, language: str, engine: str
) -> dict[str, str]:
    """The prebuilt voices that already have a stored sample for the user, with its URL
    (M49: one listing of the folder, not one lookup per voice)."""
    key = sample_language(language)
    folder = str(PurePosixPath(voice_sample_path(owner_id, engine, key, "voice")).parent)
    stored = set(await storage.list_dir_files(folder))
    return {
        voice: sample_url(voice, key, engine)
        for voice in PREBUILT_VOICES
        if voice_sample_path(owner_id, engine, key, voice) in stored
    }


async def _is_file(storage: LocalStorage, relative_path: str) -> bool:
    return await storage.exists(relative_path)


async def request_sample(
    session: AsyncSession,
    *,
    owner_id: uuid.UUID,
    voice: str,
    language: str,
    engine: str,
    storage: LocalStorage,
) -> SampleRequest:
    """The stored sample, the job already making it, or a new job (committed). 422 for a
    voice that is not prebuilt; 409 `api_key_required` without a key for a paid engine."""
    _check_voice(voice)
    key = sample_language(language)
    if await _is_file(storage, voice_sample_path(owner_id, engine, key, voice)):
        return SampleRequest(sample_url=sample_url(voice, key, engine), job=None)
    running = await session.scalar(
        select(Job)
        .where(
            Job.owner_id == owner_id,
            Job.job_type == JobType.sample_voice,
            Job.status.in_(ACTIVE_JOB_STATUSES),
            Job.payload["voice"].astext == voice,
            Job.payload["language"].astext == key,
            Job.payload["engine"].astext == engine,
        )
        .limit(1)
    )
    if running is not None:
        return SampleRequest(sample_url=None, job=running)
    job = create_account_job(
        session,
        owner_id,
        JobType.sample_voice,
        payload={"voice": voice, "language": key, "engine": engine, "text": SAMPLE_TEXTS[key]},
    )
    await session.commit()
    return SampleRequest(sample_url=None, job=job)


def job_sample_path(job: Job) -> str:
    return voice_sample_path(
        job.owner_id,
        str(job.payload["engine"]),
        str(job.payload["language"]),
        str(job.payload["voice"]),
    )


async def is_job_sample_stored(job: Job, storage: LocalStorage) -> bool:
    return await _is_file(storage, job_sample_path(job))


async def produce_sample(job: Job, *, tts_provider: TtsProvider) -> SynthesizedAudio:
    """The TTS call of a sample job, from its payload; touches no database state."""
    return await tts_provider.synthesize(
        text=str(job.payload["text"]), voice=str(job.payload["voice"]), style=None
    )


async def save_sample(job: Job, audio: SynthesizedAudio, storage: LocalStorage) -> str:
    """Store the sample (a file already there is complete: files are published atomically)
    and return its URL."""
    if not await is_job_sample_stored(job, storage):
        await storage.write_bytes(job_sample_path(job), audio.audio_mp3)
    return sample_url(
        str(job.payload["voice"]), str(job.payload["language"]), str(job.payload["engine"])
    )


async def get_sample_path(
    storage: LocalStorage, *, owner_id: uuid.UUID, voice: str, language: str, engine: str
) -> str:
    """The user's stored sample of a voice (404 when there is none yet)."""
    _check_voice(voice)
    relative_path = voice_sample_path(owner_id, engine, sample_language(language), voice)
    if not await _is_file(storage, relative_path):
        raise NotFoundError("No sample of this voice yet.", {"voice_name": voice})
    return relative_path
