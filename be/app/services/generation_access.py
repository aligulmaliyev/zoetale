"""Which jobs call a paid provider, and whether a user has such work in progress (M22).

A job that calls a provider is paid with its owner's key; the others (renders, exports,
imports, ambience restores) only run ffmpeg and need no key.

M25, the one exception to "the owner's key pays": a clip made by a platform engine (the
RunPod video engines; M27: every AI and lip-sync clip) is paid by the platform's
RUNPOD_API_KEY. Clips never need a Gemini key (M27: Veo removed); a platform engine needs
an allowed role (`PLATFORM_ENGINES_ALLOWED_ROLES`, default admin; every user in
development); otherwise 403 `engine_not_allowed`. Its job carries
`payload["platform_engine"] = true` so the runner checks the role again, not the key.

M28: ElevenLabs voices are a platform engine too (the platform's ELEVENLABS_API_KEY). A
platform job needs no key for its TTS, but still for any other engine it calls (voice
suggestions rank the voices with the text engine).
"""

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import EngineName, FeatureKey, JobStatus, JobType, UserRole
from app.db.models.job import Job
from app.errors import (
    EngineDisabledError,
    EngineNotAllowedError,
    EngineNotConfiguredError,
    FeatureDisabledError,
    StorageQuotaExceededError,
)
from app.providers.factory import ENGINES, MISSING_KEY_REASON, Engine, is_real_engine
from app.services.disk_usage import storage_full_error

# The engines each provider job calls (TEXT_PROVIDER, IMAGE_PROVIDER, ...).
JOB_ENGINES: Mapping[JobType, frozenset[Engine]] = {
    JobType.generate_script: frozenset({"text"}),
    JobType.draft_character: frozenset({"text"}),
    JobType.rewrite_scene: frozenset({"text"}),
    JobType.write_publish_kit: frozenset({"text"}),
    JobType.dub_project: frozenset({"text"}),
    JobType.generate_thumbnail: frozenset({"image"}),
    JobType.generate_motion_prompts: frozenset({"text"}),
    JobType.detect_character_regions: frozenset({"text"}),
    JobType.review_scene_image: frozenset({"text"}),
    JobType.review_audio: frozenset({"text"}),
    JobType.review_clip: frozenset({"text"}),
    JobType.describe_character_photos: frozenset({"text"}),
    JobType.describe_character_design: frozenset({"text"}),
    JobType.suggest_voices: frozenset({"text", "tts"}),
    JobType.generate_image: frozenset({"image"}),
    JobType.generate_character_design: frozenset({"image"}),
    JobType.generate_audio: frozenset({"tts"}),
    JobType.generate_line_audio: frozenset({"tts"}),
    JobType.preview_voice: frozenset({"tts"}),
    JobType.sample_voice: frozenset({"tts"}),
    JobType.design_voice: frozenset({"voice_design", "tts"}),
    JobType.generate_music: frozenset({"music"}),
}
PROVIDER_JOB_TYPES = frozenset(JOB_ENGINES)
# What the platform pays for in a platform job (M28: ElevenLabs speech; clips call no
# engine of `JOB_ENGINES`).
PLATFORM_PAID_ENGINES: frozenset[Engine] = frozenset({"tts"})


def engines_needing_key(job_type: JobType, *, platform_engine: bool) -> frozenset[Engine]:
    engines = JOB_ENGINES.get(job_type, frozenset())
    return engines - PLATFORM_PAID_ENGINES if platform_engine else engines


async def has_provider_work_in_progress(session: AsyncSession, owner_id: uuid.UUID) -> bool:
    """A queued or running job of the user that calls a provider (its key pays for it)."""
    found = await session.scalar(
        select(
            exists().where(
                Job.owner_id == owner_id,
                Job.status.in_((JobStatus.queued, JobStatus.running)),
                Job.job_type.in_(PROVIDER_JOB_TYPES),
            )
        )
    )
    return bool(found)


@dataclass(frozen=True)
class GenerationAccess:
    """What the current user may generate (M22): work with a paid engine needs their key.

    In production every provider job needs it (placeholder engines are for development
    only); in development only real (Gemini) engines do, and the server's development key
    counts as a key.
    """

    has_key: bool
    is_production: bool
    real_engines: frozenset[Engine]
    # M25: the platform engines (RunPod video), paid by the platform.
    may_use_platform_engines: bool = False
    # M38 (M23): the user's stored bytes (state-changing requests only) and storage quota.
    storage_used_bytes: int | None = None
    storage_limit_bytes: int | None = None
    # M49 (A): the disk under the media storage is critically full (state-changing
    # requests only): work that writes files, and uploads, are 503 `storage_full`.
    is_disk_full: bool = False
    # M43: the features switched off for this user, and the engines switched off for
    # everyone (with the admin's reason).
    disabled_features: frozenset[FeatureKey] = frozenset()
    disabled_engines: Mapping[EngineName, str] = field(default_factory=dict)

    def check_feature(self, key: FeatureKey) -> None:
        """403 `feature_disabled` when an admin switched the feature off for this user."""
        if key in self.disabled_features:
            raise FeatureDisabledError(FEATURE_DISABLED_MESSAGE, {"feature": key.value})

    def check_engine(self, engine: EngineName | None) -> None:
        """409 `engine_disabled` when an admin turned the engine off."""
        if engine is not None and engine in self.disabled_engines:
            reason = self.disabled_engines[engine]
            raise EngineDisabledError(
                f"{ENGINE_LABELS[engine]} is paused right now: {reason}",
                {"engine": engine.value, "reason": reason},
            )

    @classmethod
    def from_settings(
        cls, settings: Settings, *, has_key: bool, role: UserRole | None = None
    ) -> "GenerationAccess":
        return cls(
            has_key=has_key,
            is_production=settings.is_production,
            real_engines=frozenset(
                engine for engine in ENGINES if is_real_engine(settings, engine)
            ),
            may_use_platform_engines=may_use_platform_engines(settings, role),
        )

    def platform_engine_reason(self) -> str | None:
        """Why the platform engines cannot be used by this user, or None."""
        if self.may_use_platform_engines:
            return None
        return PLATFORM_ENGINE_NOT_ALLOWED_REASON

    def check_platform_engine(self) -> None:
        """403 `engine_not_allowed` unless the user's role may use the platform engines."""
        reason = self.platform_engine_reason()
        if reason is not None:
            raise EngineNotAllowedError(reason, {"reason": "engine_not_allowed"})

    def needs_key(self, engine: Engine) -> bool:
        return self.is_production or engine in self.real_engines

    def unavailable_reason(self, engine: Engine) -> str | None:
        """Why `engine` cannot be used now (no key), or None."""
        if self.needs_key(engine) and not self.has_key:
            return MISSING_KEY_REASON
        return None

    def job_needs_key(self, job_type: JobType, *, platform_engine: bool = False) -> bool:
        return any(
            self.needs_key(engine)
            for engine in engines_needing_key(job_type, platform_engine=platform_engine)
        )

    def check_job(self, job_type: JobType, *, platform_engine: bool = False) -> None:
        """409 `engine_not_configured` for real-engine work without the platform key."""
        if self.job_needs_key(job_type, platform_engine=platform_engine) and not self.has_key:
            raise EngineNotConfiguredError(
                MISSING_KEY_REASON,
                {"reason": "engine_not_configured", "job_type": job_type.value},
            )


_current_access: ContextVar[GenerationAccess | None] = ContextVar("generation_access", default=None)


@contextmanager
def granting(access: GenerationAccess) -> Iterator[None]:
    """Everything inside (a request) queues work only as `access` allows."""
    token = _current_access.set(access)
    try:
        yield
    finally:
        _current_access.reset(token)


# Jobs that write no files of their own (text calls, checks; a dub only hard-links), so the
# quota never refuses them.
FILE_FREE_JOBS = frozenset(
    {
        JobType.generate_script,
        JobType.rewrite_scene,
        JobType.draft_character,
        JobType.generate_motion_prompts,
        JobType.detect_character_regions,
        JobType.describe_character_photos,
        JobType.describe_character_design,
        JobType.review_scene_image,
        JobType.review_audio,
        JobType.write_publish_kit,
        JobType.dub_project,
    }
)


def writes_files(job_type: JobType) -> bool:
    return job_type not in FILE_FREE_JOBS


def quota_error(used_bytes: int, limit_bytes: int) -> StorageQuotaExceededError:
    return StorageQuotaExceededError(
        "Your storage is full. Delete old work (Account → Free up space) to make room.",
        {"used_bytes": used_bytes, "limit_bytes": limit_bytes},
    )


def check_disk_for_upload() -> None:
    """M49 (A): in a request, an upload is 503 `storage_full` while the disk is critically
    full (before a byte of it is written)."""
    access = _current_access.get()
    if access is not None and access.is_disk_full:
        raise storage_full_error()


def current_access() -> GenerationAccess | None:
    """The current request's access; None outside a request (the runner and the CLI
    check the key when a job runs)."""
    return _current_access.get()


FEATURE_DISABLED_MESSAGE = "This feature is switched off for your account right now."
ENGINE_LABELS: Mapping[EngineName, str] = {
    EngineName.gemini: "Gemini",
    EngineName.elevenlabs: "ElevenLabs",
    EngineName.runpod: "AI video (RunPod)",
}


def job_engine(job_type: JobType, payload: Mapping[str, Any] | None) -> EngineName | None:
    """The engine a job calls (the Python twin of `job_service.PROVIDER_GROUP`)."""
    values = payload or {}
    is_platform = values.get("platform_engine") is True
    if job_type is JobType.generate_clip:
        return EngineName.runpod if is_platform else None
    if job_type is JobType.generate_ambience:
        provider = values.get("provider")
        if provider == "runpod_foley":
            return EngineName.runpod
        if provider == "elevenlabs_sfx":
            return EngineName.elevenlabs
        return None
    if job_type in PROVIDER_JOB_TYPES:
        return EngineName.elevenlabs if is_platform else EngineName.gemini
    return None


# M43: the feature flag each job type needs.
JOB_FEATURES: Mapping[JobType, FeatureKey] = {
    JobType.generate_music: FeatureKey.music_generation,
    JobType.render_short: FeatureKey.shorts,
    JobType.dub_project: FeatureKey.dubbing,
    JobType.write_publish_kit: FeatureKey.publish_kit,
    JobType.generate_thumbnail: FeatureKey.publish_kit,
}


def check_can_queue(
    job_type: JobType,
    *,
    platform_engine: bool = False,
    payload: Mapping[str, Any] | None = None,
) -> None:
    """Called for every job queued: in a request, provider work needs the user's key; work
    for a platform engine (M25) needs an allowed role, and the key only for the engines the
    platform does not pay for (M28)."""
    access = _current_access.get()
    if access is None:
        return
    if platform_engine:
        access.check_platform_engine()
    if job_type in JOB_FEATURES:
        access.check_feature(JOB_FEATURES[job_type])
    access.check_engine(
        job_engine(job_type, {**(payload or {}), PLATFORM_ENGINE_PAYLOAD_KEY: platform_engine})
    )
    access.check_job(job_type, platform_engine=platform_engine)
    if writes_files(job_type) and access.is_disk_full:
        raise storage_full_error()
    used, limit = access.storage_used_bytes, access.storage_limit_bytes
    if writes_files(job_type) and used is not None and limit is not None and used >= limit:
        raise quota_error(used, limit)


def check_feature(key: FeatureKey) -> None:
    """In a request: 403 `feature_disabled` when the feature is off for the user."""
    access = _current_access.get()
    if access is not None:
        access.check_feature(key)


def check_can_use_platform_engines() -> None:
    """In a request: 403 `engine_not_allowed` unless the user may pick a platform engine
    (M25). Outside a request (the CLI) nothing is checked here; the runner checks the role
    when the job runs."""
    access = _current_access.get()
    if access is not None:
        access.check_platform_engine()


PLATFORM_ENGINE_NOT_ALLOWED_REASON = (
    "AI video, lip-sync, ElevenLabs voices, and generated sounds are paid by the platform "
    "and not open to your account yet."
)

# M31b: the reasons the interface translates itself, by a stable code (the English reason
# stays next to it for every other one).
type UnavailableCode = Literal["engine_not_configured", "engine_not_allowed"]


def unavailable_code(reason: str | None) -> UnavailableCode | None:
    """The code of an unavailable reason the interface translates, or None."""
    if reason == MISSING_KEY_REASON:
        return "engine_not_configured"
    if reason == PLATFORM_ENGINE_NOT_ALLOWED_REASON:
        return "engine_not_allowed"
    return None


PLATFORM_ENGINE_PAYLOAD_KEY = "platform_engine"


def may_use_platform_engines(settings: Settings, role: UserRole | None) -> bool:
    """Every user in development; in production only `PLATFORM_ENGINES_ALLOWED_ROLES`."""
    if not settings.is_production:
        return True
    return role is not None and role in settings.platform_engines_allowed_roles


def is_platform_engine_job(job: Job) -> bool:
    return (job.payload or {}).get(PLATFORM_ENGINE_PAYLOAD_KEY) is True


def job_needs_key(access: GenerationAccess, job: Job) -> bool:
    """A platform engine's work is paid by the platform, never with the owner's key; the
    job's other engines (if any) still need it."""
    return access.job_needs_key(job.job_type, platform_engine=is_platform_engine_job(job))
