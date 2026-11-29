"""The `generate_ambience` job (M31): a clip's sound, paid at most once per job.

The paid generation is recorded in `ambience_operations` (unique per job), exactly as a clip
segment in `video_operations` (`video_handler`):
- no row: insert it as `starting` and COMMIT, call `start`, then store the operation name
  as `running` and COMMIT;
- `starting` (the process died in between): it is unknown whether the generation started,
  so it fails and is never started again;
- `running`: poll it; while pending the job goes back to the queue (`JobWait`); when done,
  download the sound, convert it to AAC timed like the clip, record the cost, and store it
  as the clip version's ambience in one transaction; past the operation timeout (or on a
  permanent poll error) it is cancelled and what it used is recorded.
A failed sound never fails the clip: the job is not in `TARGET_MODELS`.

M31b: ElevenLabs Sound Effects makes the sound inside `start` (one paid HTTP call, kept in
memory), so one run starts, finds it done, and stores it. Its cost is reported by the
provider (`report_usage`, recorded by the runner on every path); `_Cost` writes only the
compute-billed (RunPod) rows.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import AmbienceProviderName, AmbientMode, CostKind, VideoOperationStatus
from app.db.models.ambience_operation import AmbienceOperation
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.errors import (
    InvalidTransitionError,
    JobFailed,
    JobWait,
    ProviderError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.media.ffmpeg import AmbienceSegment
from app.media.loudness import LoudnessTargets
from app.media.probe import probe_dimensions
from app.providers.base import (
    AmbienceProvider,
    AmbienceRequest,
    ComputeUsage,
    GeneratedAmbience,
    GeneratedVideo,
)
from app.providers.elevenlabs_tts import NOTHING_SENT_DETAIL
from app.providers.runpod_foley import FOLEY_NEGATIVE_PROMPT
from app.services.ambience_service import (
    AMBIENCE_REFERENCE,
    effective_ambient_mode,
    write_normalized_ambience,
)
from app.services.animation_service import AnimationSettings
from app.services.project_loading import get_scene
from app.services.state_machine import apply_ambience_change
from app.services.video_pricing import RUNPOD_LEDGER_PROVIDER, VideoPricing
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, clip_generated_ambience_path, scratch_file
from app.workers.video_handler import is_rejected_start

logger = logging.getLogger(__name__)

_EXTENSIONS = {
    "audio/flac": "flac",
    "audio/x-flac": "flac",
    "audio/wav": "wav",
    "audio/mpeg": "mp3",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _label(provider: AmbienceProviderName) -> str:
    match provider:
        case AmbienceProviderName.runpod_foley:
            return "RunPod"
        case AmbienceProviderName.elevenlabs_sfx:
            return "ElevenLabs"
        case _:
            return "The sound provider"


def _billing(provider: AmbienceProviderName) -> str:
    if provider is AmbienceProviderName.elevenlabs_sfx:
        return "the ElevenLabs usage"
    return "the RunPod billing"


def _is_nothing_started(error: ProviderError) -> bool:
    """Rejected (a 4xx), or the request never reached the provider (M31b: ElevenLabs'
    connection errors)."""
    return is_rejected_start(error) or error.details.get(NOTHING_SENT_DETAIL) is True


def unknown_sound_start_message(provider: AmbienceProviderName) -> str:
    return (
        "The app stopped while starting this sound generation, so it is unknown whether "
        f"{_label(provider)} started it. It may have been charged: check {_billing(provider)}. "
        "It is never started again; generate the sound again if needed."
    )


def sound_start_failure_message(error: ProviderError, provider: AmbienceProviderName) -> str:
    if _is_nothing_started(error):
        return (
            f"{_label(provider)} rejected the request: {error.message}. Nothing was "
            "generated or charged."
        )
    return (
        f"The sound generation could not be started: {error.message}. It may have started "
        f"anyway and been charged: check {_billing(provider)}. It is never started again; "
        "generate the sound again if needed."
    )


@dataclass(frozen=True)
class _Cost:
    """The ledger row of a sound billed by compute time (RunPod); none for a free one."""

    owner_id: uuid.UUID
    series_id: uuid.UUID | None
    project_id: uuid.UUID
    job_id: uuid.UUID
    provider: AmbienceProviderName
    pricing: VideoPricing

    def add(
        self, session: AsyncSession, operation: AmbienceOperation, usage: ComputeUsage | None
    ) -> None:
        if not self.pricing.is_ambience_compute_billed(self.provider):
            return
        if usage is None or (usage.billed_ms == 0 and not usage.is_estimated):
            return
        units: dict[str, object] = {"operation": operation.operation_name}
        if usage.is_estimated and usage.billed_ms == 0:
            gpu_ms = self.pricing.estimated_ambience_gpu_ms(self.provider, operation.duration_ms)
        else:
            gpu_ms = usage.billed_ms
            units |= {"delay_ms": usage.delay_ms, "execution_ms": usage.execution_ms}
        if usage.is_estimated:
            units["estimated"] = True
        units |= {
            "gpu_seconds": round(gpu_ms / 1000, 3),
            "output_seconds": round(operation.duration_ms / 1000, 3),
        }
        session.add(
            GenerationCost(
                owner_id=self.owner_id,
                series_id=self.series_id,
                project_id=self.project_id,
                job_id=self.job_id,
                kind=CostKind.ambience,
                provider=RUNPOD_LEDGER_PROVIDER,
                model=operation.model,
                units=units,
                cost_usd=self.pricing.compute_cost(gpu_ms),
            )
        )


async def _operation(session: AsyncSession, job_id: uuid.UUID) -> AmbienceOperation | None:
    return await session.scalar(
        select(AmbienceOperation)
        .where(AmbienceOperation.job_id == job_id)
        .execution_options(populate_existing=True)
    )


async def run_ambience_job(
    session: AsyncSession,
    job: Job,
    *,
    video_providers: VideoProviders,
    storage: LocalStorage,
    animation: AnimationSettings,
    pricing: VideoPricing,
    reference: LoudnessTargets = AMBIENCE_REFERENCE,
) -> None:
    """Advance the job's sound as far as possible; see the module docstring. Raises
    `JobWait` while it is pending and `ProviderError` / `JobFailed` when it failed."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    clip = await session.get(VideoClipAsset, job.target_id, populate_existing=True)
    if clip is None:
        return
    provider_name = AmbienceProviderName(str(job.payload.get("provider")))
    provider = video_providers.ambience_by_name(provider_name)
    project, _ = await get_scene(session, clip.scene_id)
    cost = _Cost(
        owner_id=project.owner_id,
        series_id=project.series_id,
        project_id=project.id,
        job_id=job.id,
        provider=provider_name,
        pricing=pricing,
    )
    operation = await _operation(session, job.id)
    if operation is None:
        if provider is None:
            raise JobFailed(
                f"The sound was queued for {provider_name.value}, which this server no longer "
                "has; generate it again.",
                {"provider": provider_name.value},
            )
        if clip.file_path is None or not clip.duration_ms:
            raise JobFailed("The clip is not finished; there is nothing to make a sound for.")
        clip_file = clip.file_path
        request_base = (str(job.payload.get("prompt") or ""), clip.duration_ms)
        await session.commit()
        width, height = await probe_dimensions(storage.media_input(clip_file))
        request = AmbienceRequest(
            video=GeneratedVideo(data=await storage.read_bytes(clip_file), mime_type="video/mp4"),
            prompt=request_base[0],
            negative_prompt=FOLEY_NEGATIVE_PROMPT,
            duration_ms=request_base[1],
            width_px=width,
            height_px=height,
        )
        operation = await _start(session, job.id, clip.id, request, provider)
    if operation.status is VideoOperationStatus.starting:
        message = unknown_sound_start_message(provider_name)
        await _fail(session, operation, message)
        raise ProviderPermanentError(message, {"operation": str(operation.id)})
    if operation.status is VideoOperationStatus.failed:
        raise ProviderPermanentError(operation.error_message or "The sound generation failed.")
    if operation.status is VideoOperationStatus.succeeded:
        return
    if provider is None:
        raise ProviderPermanentError(
            f"The sound engine {provider_name.value} is no longer configured; its generation "
            "cannot be read.",
            {"provider": provider_name.value},
        )
    project_id, scene_id, version, clip_id = project.id, clip.scene_id, clip.version, clip.id

    def path_for(extension: str) -> str:
        return clip_generated_ambience_path(project_id, scene_id, version, job.id, extension)

    await _finish(
        session,
        operation,
        provider=provider,
        storage=storage,
        animation=animation,
        cost=cost,
        clip_id=clip_id,
        path_for=path_for,
        reference=reference,
    )


async def _start(
    session: AsyncSession,
    job_id: uuid.UUID,
    clip_id: uuid.UUID,
    request: AmbienceRequest,
    provider: AmbienceProvider,
) -> AmbienceOperation:
    """Record the operation as `starting` and commit BEFORE the paid call; store its name
    right after. The unique job key makes a second start impossible."""
    operation = AmbienceOperation(
        clip_asset_id=clip_id,
        job_id=job_id,
        status=VideoOperationStatus.starting,
        provider=provider.name,
        model=provider.model,
        prompt_snapshot=request.prompt,
        duration_ms=request.duration_ms,
        started_at=_now(),
    )
    session.add(operation)
    await session.commit()
    try:
        name = await provider.start(request)
    except ProviderError as error:
        message = sound_start_failure_message(error, provider.name)
        await _fail(session, operation, message)
        raise ProviderPermanentError(
            message, {**error.details, "is_rejected": _is_nothing_started(error)}
        ) from error
    operation.operation_name = name
    operation.status = VideoOperationStatus.running
    await session.commit()
    logger.info("Sound of clip %s started: %s", clip_id, name)
    return operation


async def _fail(session: AsyncSession, operation: AmbienceOperation, message: str) -> None:
    operation.status = VideoOperationStatus.failed
    operation.error_message = message[:2000]
    operation.finished_at = _now()
    await session.commit()


async def _finish(
    session: AsyncSession,
    operation: AmbienceOperation,
    *,
    provider: AmbienceProvider,
    storage: LocalStorage,
    animation: AnimationSettings,
    cost: _Cost,
    clip_id: uuid.UUID,
    path_for: Callable[[str], str],
    reference: LoudnessTargets,
) -> None:
    name = operation.operation_name
    if name is None:
        raise ValueError(f"Sound operation {operation.id} is running without a name.")
    elapsed = _now() - (operation.started_at or _now())
    if elapsed > timedelta(seconds=animation.operation_timeout_seconds):
        message = (
            "The sound generation did not finish within "
            f"{animation.operation_timeout_seconds:.0f} s."
        )
        await _abandon(session, operation, provider, cost, message, elapsed=elapsed)
        raise ProviderPermanentError(message, {"operation": name})
    await session.commit()
    try:
        result = await provider.poll(name)
    except ProviderTransientError as error:
        logger.warning("Polling %s failed; asking again later: %s", name, error.message)
        raise JobWait(animation.poll_interval_seconds, f"sound operation {name}") from error
    except ProviderError as error:
        message = f"The sound generation's status could not be read: {error.message}"
        await _abandon(session, operation, provider, cost, message, elapsed=elapsed)
        raise ProviderPermanentError(message, {"operation": name}) from error
    if result.state == "pending":
        raise JobWait(animation.poll_interval_seconds, f"sound operation {name} is running")
    if result.state == "failed":
        message = result.error or "The sound generation failed."
        cost.add(session, operation, result.usage)
        await _fail(session, operation, message)
        raise ProviderPermanentError(message, {"operation": name})
    try:
        sound = await provider.download(name)
    except ProviderError as error:
        cost.add(session, operation, result.usage)
        await _fail(session, operation, f"The finished sound could not be downloaded: {error}")
        raise
    try:
        path = await _store(storage, operation, sound, path_for, reference)
    except ProviderError:
        cost.add(session, operation, result.usage)
        await _fail(session, operation, "The finished sound could not be read.")
        raise
    await _save(session, operation, clip_id, path, cost, result.usage)


async def _store(
    storage: LocalStorage,
    operation: AmbienceOperation,
    sound: GeneratedAmbience,
    path_for: Callable[[str], str],
    reference: LoudnessTargets,
) -> str:
    """The provider's sound converted to the clip's ambience: AAC, padded or cut to the
    clip's length (M31b: a loop repeated to fill it), at the reference loudness
    (AMBIENCE_REFERENCE_*). A new file per job; the clip's earlier ambience stays on disk."""
    extension = _EXTENSIONS.get(sound.mime_type)
    if extension is None:
        raise ProviderPermanentError(
            f"The sound came back as {sound.mime_type}, not FLAC, WAV, or MP3."
        )
    final_path = path_for("m4a")
    async with storage.job_workspace() as work:
        raw_file = scratch_file(work, path_for(extension))
        await asyncio.to_thread(raw_file.write_bytes, sound.data)
        await write_normalized_ambience(
            storage,
            segments=[
                AmbienceSegment(
                    path=raw_file,
                    duration_ms=operation.duration_ms,
                    has_audio=True,
                    is_looped=sound.is_looped,
                )
            ],
            relative_path=final_path,
            reference=reference,
        )
    return final_path


async def _save(
    session: AsyncSession,
    operation: AmbienceOperation,
    clip_id: uuid.UUID,
    path: str,
    cost: _Cost,
    usage: ComputeUsage | None,
) -> None:
    """The sound becomes the clip version's ambience, with the operation's success and its
    cost, in one transaction (the runner commits). The clip's video, status, and approval
    stay; the render goes to draft when the clip is current and its scene keeps it."""
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None:
        return
    project, scene = await get_scene(session, clip.scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None:
        return
    operation.file_path = path
    operation.status = VideoOperationStatus.succeeded
    operation.finished_at = _now()
    cost.add(session, operation, usage)
    clip.ambience_path = path
    if clip.is_current and effective_ambient_mode(project, scene) is AmbientMode.keep:
        try:
            apply_ambience_change(project)
        except InvalidTransitionError:
            logger.info("Sound stored on a frozen scene; its render is left as it is")


async def _abandon(
    session: AsyncSession,
    operation: AmbienceOperation,
    provider: AmbienceProvider,
    cost: _Cost,
    message: str,
    *,
    elapsed: timedelta,
) -> None:
    """Give up a running generation: cancel it, record what it used (the whole wait as an
    estimated upper bound when the provider reports nothing), and fail it."""
    usage = await provider.cancel(operation.operation_name or "")
    if usage is None and cost.pricing.is_ambience_compute_billed(cost.provider):
        usage = ComputeUsage(
            delay_ms=0, execution_ms=round(elapsed.total_seconds() * 1000), is_estimated=True
        )
    cost.add(session, operation, usage)
    await _fail(session, operation, message)


async def cancel_abandoned_sound(
    session: AsyncSession,
    job_id: uuid.UUID,
    *,
    video_providers: VideoProviders,
    pricing: VideoPricing,
    reason: str,
) -> bool:
    """A sound job failed for good outside the handler (crash recovery, an unexpected error
    on its last attempt): its running generation is cancelled, what it used recorded, and
    it fails. Nothing is started again. Commits."""
    operation = await _operation(session, job_id)
    if operation is None or operation.status is not VideoOperationStatus.running:
        return False
    provider = video_providers.ambience_by_name(operation.provider)
    clip = await session.get(VideoClipAsset, operation.clip_asset_id)
    if provider is None or clip is None:
        return False
    project, _ = await get_scene(session, clip.scene_id)
    cost = _Cost(
        owner_id=project.owner_id,
        series_id=project.series_id,
        project_id=project.id,
        job_id=job_id,
        provider=operation.provider,
        pricing=pricing,
    )
    elapsed = _now() - (operation.started_at or _now())
    logger.warning("Cancelling sound operation %s: %s", operation.operation_name, reason)
    await _abandon(session, operation, provider, cost, reason, elapsed=elapsed)
    return True
