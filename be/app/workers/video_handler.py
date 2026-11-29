"""The `generate_clip` job (CLAUDE.md §8 "The generate_clip job"): never pay twice.

A clip version is one or more segments; each segment is one paid generation, recorded in
`video_operations` (unique per clip version and segment). For the next unfinished segment:
- no row: wait for a free slot (`VIDEO_CONCURRENCY`, and M35a the engine's own limit),
  insert the row as `starting` and COMMIT, call `start`, then store the operation name as
  `running` and COMMIT;
- `starting` (the process died between the commit and storing the name): we cannot know
  whether the generation started, so it fails and is never started again;
- `running`: poll it; while pending the job goes back to the queue (`JobWait`) without
  holding a worker; when done, download, record the cost, and mark it `succeeded`. When the
  download fails on a network error (after the storage client's own retries), the cost is
  recorded and `finished_at` set (generated, waiting for its download); later polls
  download it again while the video is in object storage, for at most
  `DOWNLOAD_RETRY_SECONDS`. Such an operation takes no slot, is never cancelled, and its
  cost is never recorded twice;
- `succeeded`: the segment is on disk; go on;
- `failed`: the clip fails; the user regenerates (a new version, a new price).
When every segment is done they are joined (video only; the generated sound is kept apart
as the clip's ambience) and the clip goes to review.

M25: a RunPod engine is billed by compute time (M27: the only paid engine, Veo removed). Its
cost row is written from what the provider reports (`ComputeUsage`: delayTime +
executionTime), also when the job failed after running; a job we give up on (our timeout,
a permanent poll error) is cancelled first, so it stops being billed, and is never started
again: a failed operation row stays failed.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    ContentStatus,
    CostKind,
    EntitlementKey,
    VideoOperationStatus,
    VideoProviderName,
)
from app.db.models.asset import AudioAsset, ImageAsset, LineAudioAsset, VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.user import User
from app.db.models.video_operation import VideoOperation
from app.errors import (
    JobFailed,
    JobWait,
    ProviderError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.media.driving_audio import (
    DRIVING_MIME_TYPE,
    build_driving_audio_arguments,
    dialogue_spans,
    narration_spans,
)
from app.media.ffmpeg import (
    build_concat_list,
    build_join_segments_arguments,
    build_last_frame_arguments,
    run_ffmpeg,
)
from app.media.probe import probe_dimensions, probe_duration_ms
from app.media.speaker_masks import MASK_MIME_TYPE, build_mask_arguments, expanded_box
from app.providers.base import (
    MAX_LIP_SYNC_SPEAKERS,
    ComputeUsage,
    GeneratedAudio,
    GeneratedImage,
    SpeakerInput,
    VideoProvider,
    VideoRequest,
)
from app.services.ambience_service import write_ambience_or_none
from app.services.animation_service import (
    WAN_NEGATIVE_PROMPT,
    AnimationSettings,
    segment_output_ms,
    segment_prompt,
)
from app.services.character_service import read_image
from app.services.clip_generation import nag_of, segment_seed
from app.services.clip_review import queue_clip_review
from app.services.clip_sound_service import queue_automatic_sound
from app.services.entitlements import entitlement_sql
from app.services.project_loading import get_scene
from app.services.project_settings import effective_settings
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.state_machine import (
    DRIVING_AUDIO,
    SPEAKER_REGIONS,
    clip_end_frame_id,
    set_asset_status,
)
from app.services.video_pricing import VideoPricing, ledger_provider
from app.services.video_providers import VideoProviders
from app.storage.local import (
    LocalStorage,
    clip_driving_dir_path,
    clip_path,
    clip_segment_path,
    scratch_file,
)

logger = logging.getLogger(__name__)

FFMPEG_TIMEOUT_SECONDS = 300.0
DEFAULT_GAPS = DialogueGaps()
# One advisory lock serialises "count the active operations, then add one", so two jobs
# never both take the last free slot.
_SLOT_LOCK_KEY = 17_172_001
_ACTIVE = (VideoOperationStatus.starting, VideoOperationStatus.running)
# A generation that finished but could not be downloaded is downloaded again on later
# polls, waiting longer each time (at most DOWNLOAD_WAIT_MAX_SECONDS), while its video can
# still be in object storage: the bucket's lifecycle rule deletes it after a day.
DOWNLOAD_RETRY_SECONDS = 24 * 60 * 60
DOWNLOAD_WAIT_MAX_SECONDS = 300.0


def _engine_label(provider: VideoProviderName) -> str:
    match provider:
        case VideoProviderName.runpod_wan | VideoProviderName.runpod_talking_head:
            return "RunPod"
        case _:
            return "the video provider"


def _billing_hint(provider: VideoProviderName) -> str:
    match provider:
        case VideoProviderName.runpod_wan | VideoProviderName.runpod_talking_head:
            return "check the RunPod billing"
        case _:
            return "check the provider's billing"


def unknown_start_message(provider: VideoProviderName) -> str:
    """The app died between recording the operation and storing its name."""
    return (
        "The app stopped while starting this video generation, so it is unknown whether "
        f"{_engine_label(provider)} started it. It may have been charged: "
        f"{_billing_hint(provider)}. It is never started again; regenerate the clip if "
        "needed (a new generation, a new price)."
    )


def _now() -> datetime:
    return datetime.now(UTC)


async def run_clip_job(
    session: AsyncSession,
    job_id: uuid.UUID,
    clip_id: uuid.UUID,
    *,
    video_providers: VideoProviders,
    storage: LocalStorage,
    animation: AnimationSettings,
    pricing: VideoPricing,
    gaps: DialogueGaps = DEFAULT_GAPS,
    review_estimator: CostEstimator | None = None,
) -> None:
    """Advance a clip version as far as possible; see the module docstring. Raises
    `JobWait` while an operation is pending or no slot is free, and `ProviderError` when
    the clip failed. The clip is made by the provider it names, whatever the server is
    configured with afterwards; no clip is paid with a user's key (M27)."""
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    project, scene = await get_scene(session, clip.scene_id)
    video_provider = video_providers.by_name(clip.provider)
    if video_provider is None:
        raise ProviderPermanentError(
            f"The clip was queued for the {clip.provider} video provider, which this server "
            "no longer has; regenerate it.",
            {"provider": str(clip.provider)},
        )
    image = await first_image_path(session, clip)
    end_frame = await end_frame_path(session, clip)
    aspect_ratio = effective_settings(project).aspect_ratio
    series_id, project_id, scene_id = project.series_id, project.id, scene.id
    owner_id = project.owner_id
    version, segment_seconds = clip.version, list(clip.segment_seconds)
    prompt, resolution, model = clip.prompt_snapshot or "", clip.resolution, clip.model
    generation = clip.generation
    exact = video_provider.capabilities(resolution).exact_length
    output_ms = segment_output_ms(clip, video_provider)
    driving_entries = [
        item for item in clip.reference_snapshot if item.get("type") == DRIVING_AUDIO
    ]
    # M26: several characters in the picture, each with its own voice and mask.
    voices: list[dict[str, Any]] = []
    for item in clip.reference_snapshot:
        if item.get("type") == SPEAKER_REGIONS:
            recorded: Any = item.get("speakers")
            voices = list(recorded or [])
    is_cartoon = project.is_cartoon
    await session.commit()

    first_frame = await read_image(storage, image)
    # M33 Q6: the frame the clip ends on, sent with its last segment only.
    last_frame = await read_image(storage, end_frame) if end_frame is not None else None
    for index, seconds in enumerate(segment_seconds):
        operation = await _operation(session, clip_id, index)
        if operation is None:
            await _wait_for_free_slot(session, animation, video_provider.name, owner_id)
            # Built before anything is recorded or started: a failure here costs nothing.
            directory = clip_driving_dir_path(project_id, scene_id, version)
            speakers: tuple[SpeakerInput, ...] = ()
            background_mask: GeneratedImage | None = None
            driving_audio: GeneratedAudio | None = None
            if voices:
                speakers, background_mask = await _speaker_inputs(
                    session,
                    storage,
                    driving_entries,
                    voices,
                    image_path=image,
                    gaps=gaps,
                    total_ms=output_ms[index],
                    directory=directory,
                )
            elif driving_entries:
                driving_audio = await _driving_audio(
                    session,
                    storage,
                    driving_entries,
                    is_cartoon=is_cartoon,
                    gaps=gaps,
                    total_ms=output_ms[index],
                    directory=directory,
                )
            request = VideoRequest(
                first_frame=first_frame,
                prompt=segment_prompt(prompt, index),
                negative_prompt=WAN_NEGATIVE_PROMPT,
                duration_seconds=seconds,
                aspect_ratio=aspect_ratio,
                resolution=resolution,
                exact_duration_ms=output_ms[index] if exact else None,
                driving_audio=driving_audio,
                speakers=speakers,
                background_mask=background_mask,
                last_frame=last_frame if index == len(segment_seconds) - 1 else None,
                seed=segment_seed(generation, index),
                nag=nag_of(generation),
            )
            operation = await _start(session, job_id, clip_id, index, request, video_provider)
        if operation.status is VideoOperationStatus.starting:
            message = unknown_start_message(video_provider.name)
            await _fail(session, operation, message)
            raise ProviderPermanentError(message, {"segment": index})
        if operation.status is VideoOperationStatus.failed:
            raise ProviderPermanentError(
                operation.error_message or "The video generation failed.", {"segment": index}
            )
        if operation.status is VideoOperationStatus.running:
            await _finish(
                session,
                operation,
                video_provider=video_provider,
                storage=storage,
                animation=animation,
                segment_path=clip_segment_path(project_id, scene_id, version, index),
                cost=_Cost(
                    owner_id=owner_id,
                    series_id=series_id,
                    project_id=project_id,
                    job_id=job_id,
                    model=model,
                    provider=video_provider.name,
                    pricing=pricing,
                    output_ms=output_ms[index],
                ),
            )
        if index + 1 < len(segment_seconds):
            first_frame = await _last_frame(storage, operation)

    await _complete(
        session,
        clip_id,
        storage=storage,
        project_id=project_id,
        scene_id=scene_id,
        video_providers=video_providers,
        pricing=pricing,
        review_estimator=review_estimator,
    )


async def _driving_audio(
    session: AsyncSession,
    storage: LocalStorage,
    entries: list[dict[str, Any]],
    *,
    is_cartoon: bool,
    gaps: DialogueGaps,
    total_ms: int,
    directory: str,
) -> GeneratedAudio:
    """The speech a lip-sync clip is made from (M25), built from the very audio versions
    recorded when it was queued: the voiceover, or the lines at the render's offsets with
    only the speaking character's kept. Kept next to the clip's segments."""
    files = await _driving_files(session, entries, is_cartoon=is_cartoon)
    if is_cartoon:
        speakers = _line_speakers(entries)
        speaker = next(
            (s for s, entry in zip(speakers, entries, strict=True) if entry.get("speaks")), None
        )
        if speaker is None:
            raise JobFailed(
                "No line of this lip-sync clip is spoken by a character in the picture.",
                {"reason": "no_speaker_shown"},
            )
        spans = dialogue_spans(
            speakers,
            [duration_ms for _, duration_ms in files],
            speaker_id=speaker,
            same_speaker_gap_ms=gaps.same_speaker_ms,
            speaker_change_gap_ms=gaps.speaker_change_ms,
        )
    else:
        spans = narration_spans(files[0][1])
    # Kept next to the clip's segments: a rerun after a crash makes them again.
    await storage.remove_dir(directory)
    async with storage.job_workspace() as work:
        output = scratch_file(work, f"{directory}/audio.wav")
        await run_ffmpeg(
            build_driving_audio_arguments(
                inputs=[(storage.media_input(files[span.index][0]), span) for span in spans],
                total_ms=total_ms,
                output_path=output,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        data = await _publish_kept(storage, output, f"{directory}/audio.wav")
    return GeneratedAudio(data=data, mime_type=DRIVING_MIME_TYPE)


async def _publish_kept(storage: LocalStorage, work_file: Path, relative_path: str) -> bytes:
    """A file the job made and keeps (a lip-sync clip's driving audio and masks): its
    bytes for the request, then stored at `relative_path`."""
    data = await asyncio.to_thread(work_file.read_bytes)
    await storage.move_into_place(work_file, relative_path)
    return data


async def _driving_files(
    session: AsyncSession, entries: list[dict[str, Any]], *, is_cartoon: bool
) -> list[tuple[str, int]]:
    """Each recorded speech asset's file and measured length, in order."""
    files: list[tuple[str, int]] = []
    for entry in entries:
        asset_id = uuid.UUID(str(entry["id"]))
        asset: AudioAsset | LineAudioAsset | None = (
            await session.get(LineAudioAsset, asset_id)
            if is_cartoon
            else await session.get(AudioAsset, asset_id)
        )
        if asset is None or asset.file_path is None or not asset.duration_ms:
            raise JobFailed(
                "The audio this lip-sync clip was planned from is gone; regenerate the clip.",
                {"reason": "driving_audio_missing"},
            )
        files.append((asset.file_path, asset.duration_ms))
    return files


def _line_speakers(entries: list[dict[str, Any]]) -> list[uuid.UUID | None]:
    return [
        uuid.UUID(str(entry["speaker_id"])) if entry.get("speaker_id") else None
        for entry in entries
    ]


async def _speaker_inputs(
    session: AsyncSession,
    storage: LocalStorage,
    entries: list[dict[str, Any]],
    voices: list[dict[str, Any]],
    *,
    image_path: str,
    gaps: DialogueGaps,
    total_ms: int,
    directory: str,
) -> tuple[tuple[SpeakerInput, ...], GeneratedImage]:
    """The voices of a lip-sync clip with several characters (M26), from the very audio
    versions and boxes recorded when it was queued: per character its own lines at the
    render's offsets (silence elsewhere, also for a character who does not speak) and the
    mask of its grown box at the image's size; then the background mask. Kept next to the
    clip's segments."""
    if not 2 <= len(voices) <= MAX_LIP_SYNC_SPEAKERS:
        raise JobFailed(
            f"A lip-sync clip with several characters has 2 to {MAX_LIP_SYNC_SPEAKERS} "
            "voices; regenerate the clip.",
            {"reason": "voices_invalid"},
        )
    files = await _driving_files(session, entries, is_cartoon=True)
    line_speakers = _line_speakers(entries)
    durations = [duration_ms for _, duration_ms in files]
    width, height = await probe_dimensions(storage.media_input(image_path))
    boxes = [expanded_box(voice["box"]) for voice in voices]
    # Kept next to the clip's segments: a rerun after a crash makes them again.
    await storage.remove_dir(directory)
    speakers: list[SpeakerInput] = []
    async with storage.job_workspace() as work:
        for number, (voice, box) in enumerate(zip(voices, boxes, strict=True)):
            spans = dialogue_spans(
                line_speakers,
                durations,
                speaker_id=uuid.UUID(str(voice["character_id"])),
                same_speaker_gap_ms=gaps.same_speaker_ms,
                speaker_change_gap_ms=gaps.speaker_change_ms,
            )
            audio_name = f"{directory}/speaker-{number}.wav"
            audio_path = scratch_file(work, audio_name)
            await run_ffmpeg(
                build_driving_audio_arguments(
                    inputs=[(storage.media_input(files[span.index][0]), span) for span in spans],
                    total_ms=total_ms,
                    output_path=audio_path,
                ),
                timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
            )
            mask_name = f"{directory}/mask-{number}.png"
            mask_path = scratch_file(work, mask_name)
            await run_ffmpeg(
                build_mask_arguments(
                    width=width,
                    height=height,
                    boxes=[box],
                    is_background=False,
                    output_path=mask_path,
                ),
                timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
            )
            speakers.append(
                SpeakerInput(
                    audio=GeneratedAudio(
                        data=await _publish_kept(storage, audio_path, audio_name),
                        mime_type=DRIVING_MIME_TYPE,
                    ),
                    mask=GeneratedImage(
                        data=await _publish_kept(storage, mask_path, mask_name),
                        mime_type=MASK_MIME_TYPE,
                    ),
                )
            )
        background_name = f"{directory}/mask-background.png"
        background_path = scratch_file(work, background_name)
        await run_ffmpeg(
            build_mask_arguments(
                width=width,
                height=height,
                boxes=boxes,
                is_background=True,
                output_path=background_path,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        background = GeneratedImage(
            data=await _publish_kept(storage, background_path, background_name),
            mime_type=MASK_MIME_TYPE,
        )
    return tuple(speakers), background


async def first_image_path(session: AsyncSession, clip: VideoClipAsset) -> str:
    """The file of the image the clip starts from (recorded when it was queued)."""
    image_id = next(
        (item["id"] for item in clip.reference_snapshot if item.get("type") == "scene_image"),
        None,
    )
    image = await session.get(ImageAsset, uuid.UUID(image_id)) if image_id else None
    if image is None or image.file_path is None:
        raise ProviderPermanentError(
            "The image this clip starts from is gone; regenerate the clip.", {}
        )
    return image.file_path


async def end_frame_path(session: AsyncSession, clip: VideoClipAsset) -> str | None:
    """M33 Q6: the file of the end frame the clip ends on (None: it has none)."""
    end_frame_id = clip_end_frame_id(clip)
    if end_frame_id is None:
        return None
    end_frame = await session.get(ImageAsset, uuid.UUID(end_frame_id))
    if end_frame is None or end_frame.file_path is None:
        raise ProviderPermanentError(
            "The end frame this clip ends on is gone; regenerate the clip.", {}
        )
    return end_frame.file_path


async def _operation(
    session: AsyncSession, clip_id: uuid.UUID, index: int
) -> VideoOperation | None:
    return await session.scalar(
        select(VideoOperation)
        .where(VideoOperation.clip_asset_id == clip_id, VideoOperation.segment_index == index)
        .execution_options(populate_existing=True)
    )


async def _wait_for_free_slot(
    session: AsyncSession,
    animation: AnimationSettings,
    provider: VideoProviderName,
    owner_id: uuid.UUID,
) -> None:
    """Raise `JobWait` while `concurrency` operations are starting or running, or (M35a)
    while the engine's own limit is reached (its endpoint has no free worker), or (M38)
    while the clip's owner has their limit of operations running. Leaves the advisory lock
    taken: the caller inserts its row in the same transaction."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SLOT_LOCK_KEY})
    # A generation that finished and only waits for its download runs nothing any more.
    rows = await session.execute(
        select(VideoClipAsset.provider, func.count())
        .select_from(VideoOperation)
        .join(VideoClipAsset, VideoClipAsset.id == VideoOperation.clip_asset_id)
        .where(VideoOperation.status.in_(_ACTIVE), VideoOperation.finished_at.is_(None))
        .group_by(VideoClipAsset.provider)
    )
    active = {row[0]: row[1] for row in rows.all()}
    engine_limit = animation.engine_concurrency.get(provider)
    if sum(active.values()) >= animation.concurrency:
        await session.rollback()
        raise JobWait(animation.poll_interval_seconds, "every video slot is busy")
    if engine_limit is not None and active.get(provider, 0) >= engine_limit:
        await session.rollback()
        raise JobWait(animation.poll_interval_seconds, f"every {provider.value} slot is busy")
    owner_active = await session.scalar(
        select(func.count())
        .select_from(VideoOperation)
        .join(Job, Job.id == VideoOperation.job_id)
        .where(
            Job.owner_id == owner_id,
            VideoOperation.status.in_(_ACTIVE),
            VideoOperation.finished_at.is_(None),
        )
    )
    owner_limit = await session.scalar(
        select(
            entitlement_sql(
                EntitlementKey.video_concurrency,
                override=User.video_concurrency,
                default=animation.user_concurrency,
            )
        ).where(User.id == owner_id)
    )
    if owner_limit is not None and (owner_active or 0) >= owner_limit:
        await session.rollback()
        raise JobWait(animation.poll_interval_seconds, "the user's video slots are busy")


async def _start(
    session: AsyncSession,
    job_id: uuid.UUID,
    clip_id: uuid.UUID,
    index: int,
    request: VideoRequest,
    video_provider: VideoProvider,
) -> VideoOperation:
    """Record the operation as `starting` and commit BEFORE the paid call; store its name
    right after. The unique (clip, segment) key makes a second start impossible."""
    operation = VideoOperation(
        clip_asset_id=clip_id,
        segment_index=index,
        job_id=job_id,
        status=VideoOperationStatus.starting,
        duration_seconds=request.duration_seconds,
        started_at=_now(),
    )
    session.add(operation)
    await session.commit()
    try:
        name = await video_provider.start(request)
    except ProviderError as error:
        await _wait_after_upload_failure(session, job_id, operation, error)
        message = start_failure_message(error, video_provider.name)
        await _fail(session, operation, message)
        raise ProviderPermanentError(
            message, {**error.details, "is_rejected": is_rejected_start(error)}
        ) from error
    operation.operation_name = name
    operation.status = VideoOperationStatus.running
    await session.commit()
    logger.info("Video segment %d of clip %s started: %s", index, clip_id, name)
    return operation


# M37: a transient failure to upload the inputs (nothing started) waits and tries again.
UPLOAD_RETRY_DELAYS_SECONDS = (30, 60, 120)


async def _wait_after_upload_failure(
    session: AsyncSession, job_id: uuid.UUID, operation: VideoOperation, error: ProviderError
) -> None:
    """M37: the inputs could not be uploaded because of a network error: nothing was
    started (`/run` was never called), so the `starting` row is deleted (freeing the
    segment's unique key) and the job waits 30, 60, then 120 s before trying again. Returns
    (and the caller fails the clip) for any other error or after the third retry."""
    if not (
        isinstance(error, ProviderTransientError)
        and error.details.get("upload_failed") is True
        and error.details.get("nothing_started") is True
    ):
        return
    job = await session.get(Job, job_id)
    retries = int((job.payload or {}).get("upload_retries", 0)) if job else 0
    if job is None or retries >= len(UPLOAD_RETRY_DELAYS_SECONDS):
        return
    await session.delete(operation)
    job.payload = {**(job.payload or {}), "upload_retries": retries + 1}
    await session.commit()
    delay = UPLOAD_RETRY_DELAYS_SECONDS[retries]
    logger.warning(
        "Clip inputs not uploaded (%s); nothing was started, trying again in %d s.",
        error.message,
        delay,
    )
    raise JobWait(delay, f"Inputs not uploaded; retry {retries + 1} in {delay} s.")


# 408 is a timeout: the request may have reached the model.
_AMBIGUOUS_CLIENT_STATUS_CODES = frozenset({408})


def is_rejected_start(error: ProviderError) -> bool:
    """A 4xx answer to `start` (bad request, unsupported parameter, rate limit, ...): the
    provider rejected the request and generated nothing; or a failure before the paid call
    was made at all (`nothing_started`, e.g. a RunPod input upload). Timeouts, 5xx, and
    errors without a status leave it unknown whether a paid generation started."""
    if error.details.get("nothing_started") is True:
        return True
    status_code = error.details.get("status_code")
    return (
        isinstance(status_code, int)
        and 400 <= status_code < 500
        and status_code not in _AMBIGUOUS_CLIENT_STATUS_CODES
    )


def start_failure_message(error: ProviderError, provider: VideoProviderName) -> str:
    if is_rejected_start(error):
        return (
            f"{_engine_label(provider)} rejected the request: {error.message}. Nothing was "
            "generated or charged; regenerate the clip once the cause is fixed."
        )
    return (
        f"The generation could not be started: {error.message}. It may have started anyway "
        f"and been charged: {_billing_hint(provider)}. It is never started again; "
        "regenerate the clip if needed."
    )


async def _fail(session: AsyncSession, operation: VideoOperation, message: str) -> None:
    operation.status = VideoOperationStatus.failed
    operation.error_message = message[:2000]
    operation.finished_at = _now()
    await session.commit()


@dataclass(frozen=True)
class _Cost:
    """The ledger row of one segment: by the compute time the provider reports (M25,
    RunPod), written when the segment is finished or failed after running; none for a
    free provider."""

    owner_id: uuid.UUID
    series_id: uuid.UUID | None
    project_id: uuid.UUID
    job_id: uuid.UUID
    model: str
    provider: VideoProviderName
    pricing: VideoPricing
    # The segment's planned output length.
    output_ms: int

    def row(self, operation: VideoOperation, usage: ComputeUsage | None) -> GenerationCost | None:
        """None when nothing was billed (a free provider, or a compute-billed job that never
        ran)."""
        if not self.pricing.is_compute_billed(self.provider):
            return None
        if usage is None or (usage.billed_ms == 0 and not usage.is_estimated):
            return None
        units: dict[str, object] = {
            "segment": operation.segment_index,
            "operation": operation.operation_name,
        }
        if usage.is_estimated and usage.billed_ms == 0:
            gpu_ms = self.pricing.estimated_gpu_ms(self.provider, self.output_ms)
        else:
            gpu_ms = usage.billed_ms
            units |= {"delay_ms": usage.delay_ms, "execution_ms": usage.execution_ms}
        if usage.is_estimated:
            units["estimated"] = True
        units |= {
            "gpu_seconds": round(gpu_ms / 1000, 3),
            "output_seconds": round(self.output_ms / 1000, 3),
        }
        cost = self.pricing.compute_cost(gpu_ms)
        return GenerationCost(
            owner_id=self.owner_id,
            series_id=self.series_id,
            project_id=self.project_id,
            job_id=self.job_id,
            kind=CostKind.video,
            provider=ledger_provider(self.provider),
            model=self.model,
            units=units,
            cost_usd=cost,
        )

    def add(
        self, session: AsyncSession, operation: VideoOperation, usage: ComputeUsage | None
    ) -> None:
        row = self.row(operation, usage)
        if row is not None:
            session.add(row)


async def _finish(
    session: AsyncSession,
    operation: VideoOperation,
    *,
    video_provider: VideoProvider,
    storage: LocalStorage,
    animation: AnimationSettings,
    segment_path: str,
    cost: _Cost,
) -> None:
    """Poll a running operation; when done, download the segment and record its cost in the
    same transaction as `succeeded`. A finished generation whose download fails on a network
    error records its cost and `finished_at` instead (it was generated and billed) and is
    downloaded again on a later poll; its cost is recorded once."""
    name = operation.operation_name
    if name is None:
        raise ValueError(f"Operation {operation.id} is running without a name.")
    # Set while running: generated and costed, only the download is missing.
    generated_at = operation.finished_at
    now = _now()
    elapsed = now - (operation.started_at or now)
    if generated_at is None and elapsed > timedelta(seconds=animation.operation_timeout_seconds):
        message = (
            f"The generation did not finish within {animation.operation_timeout_seconds:.0f} s."
        )
        await _abandon(session, operation, video_provider, cost, message, elapsed=elapsed)
        raise ProviderPermanentError(message, {"operation": name})
    if generated_at is not None and now - generated_at > timedelta(seconds=DOWNLOAD_RETRY_SECONDS):
        message = (
            "The video was generated and charged, but it could not be downloaded from object "
            f"storage within {DOWNLOAD_RETRY_SECONDS // 3600} hours. It is never started "
            "again; regenerate the clip if needed."
        )
        await _fail(session, operation, message)
        raise ProviderPermanentError(message, {"operation": name})
    await session.commit()
    try:
        result = await video_provider.poll(name)
    except ProviderTransientError as error:
        # The provider could not be asked now (after its own retries): ask again later, up
        # to the operation timeout, rather than give up a paid generation.
        logger.warning("Polling %s failed; asking again later: %s", name, error.message)
        raise JobWait(animation.poll_interval_seconds, f"video operation {name}") from error
    except ProviderError as error:
        message = f"The generation's status could not be read: {error.message}"
        await _abandon(session, operation, video_provider, cost, message, elapsed=elapsed)
        raise ProviderPermanentError(message, {"operation": name}) from error
    if result.state == "pending":
        # M36: RunPod's own state, for the ETA (`GET /projects/{id}/clips/eta`).
        if result.provider_status is not None:
            operation.provider_status = result.provider_status
            operation.execution_ms = result.execution_ms
            await session.commit()
        raise JobWait(animation.poll_interval_seconds, f"video operation {name} is running")
    if result.state == "failed":
        message = result.error or "The video generation failed."
        if generated_at is not None:
            # E.g. RunPod forgot the job and object storage no longer has the video.
            message = f"The video was generated and charged, but not downloaded: {message}"
        elif result.usage is not None:
            # RunPod bills the time a job ran even when it failed (`usage`).
            cost.add(session, operation, result.usage)
        await _fail(session, operation, message)
        raise ProviderPermanentError(message, {"operation": name})
    try:
        video = await video_provider.download(name)
    except ProviderTransientError as error:
        # Generated and billed, and still in object storage: record the cost now (once,
        # with the times RunPod reports only for 30 minutes) and download it later.
        if generated_at is None:
            cost.add(session, operation, result.usage)
            operation.finished_at = generated_at = _now()
        await session.commit()
        wait = download_wait_seconds(_now() - generated_at, animation.poll_interval_seconds)
        logger.warning(
            "Downloading %s failed; trying again in %.0f s: %s", name, wait, error.message
        )
        raise JobWait(wait, f"download of video operation {name}") from error
    except ProviderError as error:
        # Generated (and billed), but not downloadable (e.g. the video is missing).
        if generated_at is None:
            cost.add(session, operation, result.usage)
        await _fail(session, operation, f"The finished video could not be downloaded: {error}")
        raise
    await storage.remove_orphan_file(segment_path)
    await storage.write_bytes(segment_path, video.data)
    operation.file_path = segment_path
    operation.status = VideoOperationStatus.succeeded
    if generated_at is None:
        operation.finished_at = _now()
        cost.add(session, operation, result.usage)
    await session.commit()


def download_wait_seconds(waited: timedelta, poll_interval_seconds: float) -> float:
    """How long a finished generation waits before its next download attempt (pure): the
    poll interval at first, then a tenth of the time waited since it finished, at most
    `DOWNLOAD_WAIT_MAX_SECONDS`."""
    return min(DOWNLOAD_WAIT_MAX_SECONDS, max(poll_interval_seconds, waited.total_seconds() / 10))


async def _abandon(
    session: AsyncSession,
    operation: VideoOperation,
    video_provider: VideoProvider,
    cost: _Cost,
    message: str,
    *,
    elapsed: timedelta,
) -> None:
    """Give up a running operation: cancel it (so a compute-billed job stops being billed),
    record what it used, and fail it. Never started again: the row stays failed. When a
    compute-billed provider reports no times, the whole wait is recorded as an estimated
    upper bound. A generation that finished and only waits for its download (`finished_at`)
    runs nothing and is already costed: it only fails."""
    if operation.finished_at is None:
        usage = await video_provider.cancel(operation.operation_name or "")
        if usage is None and cost.pricing.is_compute_billed(cost.provider):
            usage = ComputeUsage(
                delay_ms=0, execution_ms=round(elapsed.total_seconds() * 1000), is_estimated=True
            )
        cost.add(session, operation, usage)
    await _fail(session, operation, message)


async def cancel_abandoned_operations(
    session: AsyncSession,
    clip_id: uuid.UUID,
    *,
    video_providers: VideoProviders,
    pricing: VideoPricing,
    reason: str,
) -> int:
    """A clip job failed for good outside the handler (crash recovery, an unexpected error
    on its last attempt): its running operations of a compute-billed engine (M25, RunPod)
    are cancelled so they stop being billed, what they used is recorded, and they fail.
    Nothing is started again. Returns how many were cancelled; commits."""
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or not pricing.is_compute_billed(clip.provider):
        return 0
    provider = video_providers.by_name(clip.provider)
    if provider is None:
        return 0
    running = list(
        await session.scalars(
            select(VideoOperation)
            .where(
                VideoOperation.clip_asset_id == clip_id,
                VideoOperation.status == VideoOperationStatus.running,
            )
            .execution_options(populate_existing=True)
        )
    )
    if not running:
        return 0
    project, _ = await get_scene(session, clip.scene_id)
    output_ms = segment_output_ms(clip, provider)
    for operation in running:
        cost = _Cost(
            owner_id=project.owner_id,
            series_id=project.series_id,
            project_id=project.id,
            job_id=operation.job_id,
            model=clip.model,
            provider=clip.provider,
            pricing=pricing,
            output_ms=output_ms[min(operation.segment_index, len(output_ms) - 1)],
        )
        elapsed = _now() - (operation.started_at or _now())
        logger.warning("Cancelling video operation %s: %s", operation.operation_name, reason)
        await _abandon(session, operation, provider, cost, reason, elapsed=elapsed)
    return len(running)


async def _last_frame(storage: LocalStorage, operation: VideoOperation) -> GeneratedImage:
    """The last frame of a finished segment: the first frame of the next one."""
    if operation.file_path is None:
        raise ValueError(f"Segment {operation.id} has no file.")
    frame_path = operation.file_path.removesuffix(".mp4") + "-last.png"
    await storage.remove_orphan_file(frame_path)
    async with storage.job_workspace() as work:
        output = scratch_file(work, frame_path)
        await run_ffmpeg(
            build_last_frame_arguments(
                video_path=storage.media_input(operation.file_path), output_path=output
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        data = await _publish_kept(storage, output, frame_path)
    return GeneratedImage(data=data, mime_type="image/png")


async def _complete(
    session: AsyncSession,
    clip_id: uuid.UUID,
    *,
    storage: LocalStorage,
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    video_providers: VideoProviders,
    pricing: VideoPricing,
    review_estimator: CostEstimator | None = None,
) -> None:
    """Join the segments (video only), keep their sound as the clip's ambience, and send the
    clip to review; the runner commits. M31: a RunPod clip (silent) of a scene that keeps
    its ambience gets its generated sound queued in the same transaction (best effort).
    M33: so does the clip's check, with `review_estimator` (None: no check)."""
    operations = list(
        await session.scalars(
            select(VideoOperation)
            .where(VideoOperation.clip_asset_id == clip_id)
            .order_by(VideoOperation.segment_index)
        )
    )
    segment_files = [storage.media_input(op.file_path) for op in operations if op.file_path]
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None:
        return
    relative_path = clip_path(project_id, scene_id, clip.version)
    await session.commit()
    async with storage.job_workspace() as work:
        list_file = scratch_file(work, relative_path, ".segments.txt")
        await asyncio.to_thread(
            list_file.write_text, build_concat_list(segment_files), encoding="utf-8"
        )
        temporary = scratch_file(work, relative_path)
        await run_ffmpeg(
            build_join_segments_arguments(concat_list_path=list_file, output_path=temporary),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        duration_ms = await probe_duration_ms(temporary, stream="v:0")
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(temporary, relative_path)
    ambience_path = await write_ambience_or_none(
        storage,
        project_id=project_id,
        scene_id=scene_id,
        version=clip.version,
        segment_paths=[op.file_path for op in operations if op.file_path],
    )

    project, scene = await get_scene(session, scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    clip.file_path = relative_path
    clip.duration_ms = duration_ms
    clip.ambience_path = ambience_path
    set_asset_status(project, clip, ContentStatus.pending_approval)
    if review_estimator is not None:
        await queue_clip_review(session, project, scene, clip, estimator=review_estimator)
    if ambience_path is None:
        await queue_automatic_sound(
            session, project, scene, clip, video_providers=video_providers, pricing=pricing
        )
