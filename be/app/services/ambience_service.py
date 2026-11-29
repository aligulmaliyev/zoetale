"""The ambient layer of scenes (CLAUDE.md §5 "Sound: ambience and music"): the sound a
video provider generated with a clip, kept apart from the clip's video, and each scene's
keep / drop choice.

Writing a clip's ambience is ffmpeg only (free): it runs in the `generate_clip` job when the
clip is joined, and in a `restore_ambience` job for clips made before M19.
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    AmbientMode,
    ContentStatus,
    JobType,
    VideoOperationStatus,
    VideoProviderName,
)
from app.db.models.asset import VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.video_operation import VideoOperation
from app.errors import AppError, FfmpegError, InvalidTransitionError, JobFailed, NotFoundError
from app.media.ffmpeg import (
    AmbienceSegment,
    build_ambience_arguments,
    build_ambience_loudness_arguments,
    run_ffmpeg,
)
from app.media.loudness import (
    LoudnessTargets,
    measure_filter,
    measure_loudness,
    normalize_filter,
)
from app.media.probe import probe_duration_ms, probe_has_audio
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.ownership import only_visible
from app.services.project_loading import get_scene
from app.services.project_settings import effective_settings
from app.services.state_machine import (
    Invalidation,
    apply_ambience_change,
    check_scenes_can_change,
)
from app.storage.local import LocalStorage, clip_ambience_path, scratch_file

logger = logging.getLogger(__name__)

FFMPEG_TIMEOUT_SECONDS = 300.0


def effective_ambient_mode(project: Project, scene: Scene) -> AmbientMode:
    """The scene's own choice, or its project's (episode: its series') default."""
    return scene.ambient_mode or effective_settings(project).ambient_mode


def is_ambience_heard(project: Project, scene: Scene) -> bool:
    """Whether the render plays the scene's current clip's ambience."""
    clip = scene.current_clip
    return (
        clip is not None
        and clip.ambience_path is not None
        and effective_ambient_mode(project, scene) is AmbientMode.keep
    )


async def segment_files(session: AsyncSession, clip_id: uuid.UUID) -> list[str]:
    """The downloaded segments of a clip version, in order; empty unless every segment
    succeeded and has its file."""
    operations = list(
        await session.scalars(
            select(VideoOperation)
            .where(VideoOperation.clip_asset_id == clip_id)
            .order_by(VideoOperation.segment_index)
        )
    )
    if not operations or any(
        operation.status is not VideoOperationStatus.succeeded or operation.file_path is None
        for operation in operations
    ):
        return []
    return [operation.file_path for operation in operations if operation.file_path is not None]


async def write_ambience(
    storage: LocalStorage,
    *,
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    version: int,
    segment_paths: list[str],
) -> str | None:
    """Join the segments' sound into the clip version's ambience file; returns its path, or
    None when no segment has sound. A crashed attempt's leftover is replaced."""
    segments = [
        AmbienceSegment(
            path=storage.media_input(path),
            duration_ms=await probe_duration_ms(storage.media_input(path), stream="v:0"),
            has_audio=await probe_has_audio(storage.media_input(path)),
        )
        for path in segment_paths
    ]
    if not any(segment.has_audio for segment in segments):
        return None
    relative_path = clip_ambience_path(project_id, scene_id, version)
    async with storage.job_workspace() as work:
        partial = scratch_file(work, relative_path, ".m4a")
        await run_ffmpeg(
            build_ambience_arguments(segments=segments, output_path=partial),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(partial, relative_path)
    return relative_path


# The reference level of a stored clip sound (AMBIENCE_REFERENCE_*).
AMBIENCE_REFERENCE = LoudnessTargets(
    integrated_lufs=-20.0, true_peak_dbtp=-2.0, loudness_range_lu=20.0
)


def ambience_reference(settings: Settings) -> LoudnessTargets:
    return LoudnessTargets(
        integrated_lufs=settings.ambience_reference_lufs,
        true_peak_dbtp=settings.ambience_reference_true_peak_dbtp,
        loudness_range_lu=settings.ambience_reference_range_lu,
    )


async def write_normalized_ambience(
    storage: LocalStorage,
    *,
    segments: list[AmbienceSegment],
    relative_path: str,
    reference: LoudnessTargets,
) -> None:
    """Store a generated or uploaded clip sound at `relative_path` (AAC, timed like
    `build_ambience_arguments`), normalized to the reference loudness with two-pass
    `loudnorm` (one linear gain when the true peak allows it), so AMBIENT_LEVEL_DB means the
    same for every source (one ElevenLabs sound came back at -48 LUFS, inaudible under the
    voices). Silence (below -70 LUFS) is kept as it is, never boosted. A crashed attempt's
    leftover is replaced; a report ffmpeg did not print is an `FfmpegError`."""
    try:
        measured = await measure_loudness(
            build_ambience_loudness_arguments(
                segments=segments, measure_filter=measure_filter(reference)
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
    except ValueError as error:
        raise FfmpegError(f"The sound's loudness could not be measured: {error}") from error
    async with storage.job_workspace() as work:
        partial = scratch_file(work, relative_path, ".m4a")
        await run_ffmpeg(
            build_ambience_arguments(
                segments=segments,
                output_path=partial,
                loudness_filter=normalize_filter(reference, measured),
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(partial, relative_path)
    logger.info(
        "Clip sound stored at the reference level: measured %s LUFS, target %s LUFS",
        "silence" if measured is None else f"{measured.integrated_lufs:.1f}",
        f"{reference.integrated_lufs:g}",
    )


async def write_ambience_or_none(
    storage: LocalStorage,
    *,
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    version: int,
    segment_paths: list[str],
) -> str | None:
    """`write_ambience` for a new clip: a failure leaves the clip without ambience (logged)
    rather than failing a clip that was paid for."""
    try:
        return await write_ambience(
            storage,
            project_id=project_id,
            scene_id=scene_id,
            version=version,
            segment_paths=segment_paths,
        )
    except AppError as error:
        logger.warning("The clip's ambience could not be written: %s", error)
        return None


# --- Keep / drop ----------------------------------------------------------------------------


def set_scene_ambient_mode(
    project: Project, scene: Scene, mode: AmbientMode | None
) -> list[Invalidation]:
    """Keep, drop, or follow the default (None). The render goes to draft when what it
    plays changes; 409 while the render is generating (and for a completed episode)."""
    if mode == scene.ambient_mode:
        return []
    was_heard = is_ambience_heard(project, scene)
    check_scenes_can_change(project)
    scene.ambient_mode = mode
    if is_ambience_heard(project, scene) == was_heard:
        return []
    return apply_ambience_change(project)


# --- Restore (clips made before M19) --------------------------------------------------------


async def load_clip(
    session: AsyncSession, clip_id: uuid.UUID, *, for_update: bool
) -> tuple[Project, Scene, VideoClipAsset]:
    """A clip version of the user's with its project and scene (404 otherwise)."""
    scene_id = await session.scalar(
        only_visible(
            select(VideoClipAsset.scene_id)
            .join(Scene, Scene.id == VideoClipAsset.scene_id)
            .join(Project, Project.id == Scene.project_id)
            .where(VideoClipAsset.id == clip_id),
            Project.owner_id,
        )
    )
    if scene_id is None:
        raise NotFoundError("Clip not found.", {"clip_id": str(clip_id)})
    project, scene = await get_scene(session, scene_id, for_update=for_update)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None:
        raise NotFoundError("Clip not found.", {"clip_id": str(clip_id)})
    return project, scene, clip


async def queue_restore_ambience(
    session: AsyncSession, scene_id: uuid.UUID, clip_id: uuid.UUID, *, storage: LocalStorage
) -> Job:
    """Queue a free `restore_ambience` job for a Veo clip made without its ambience (before
    M19 kept it); commits. 409 for any other clip (no sound in its segments), when it already
    has one, is not finished, its segments are gone, a restore is already running, or scenes
    cannot change (render generating, completed episode)."""
    project, scene, clip = await load_clip(session, clip_id, for_update=True)
    if scene.id != scene_id:
        raise NotFoundError("Clip not found.", {"clip_id": str(clip_id)})
    details = {"clip_id": str(clip.id)}
    if clip.ambience_path is not None:
        raise InvalidTransitionError("The clip already has its ambience.", details)
    if clip.provider is not VideoProviderName.gemini:
        raise InvalidTransitionError(
            "Only clips made with Veo kept a sound in their segments; this clip has none to "
            "restore.",
            {**details, "provider": clip.provider.value},
        )
    if clip.file_path is None or clip.status in (ContentStatus.generating, ContentStatus.failed):
        raise InvalidTransitionError("Only a finished clip can get its ambience back.", details)
    check_scenes_can_change(project)
    paths = await segment_files(session, clip.id)
    if not paths or not all([await storage.exists(path) for path in paths]):
        raise InvalidTransitionError(
            "The clip's downloaded segments are gone; its ambience cannot be restored.", details
        )
    running = await session.scalar(
        select(Job.id)
        .where(
            Job.job_type == JobType.restore_ambience,
            Job.target_id == clip.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .limit(1)
    )
    if running is not None:
        raise InvalidTransitionError("The ambience is already being restored.", details)
    job = create_job(session, project, JobType.restore_ambience, target_id=clip.id)
    await session.commit()
    return job


async def restore_ambience(session: AsyncSession, job: Job, *, storage: LocalStorage) -> None:
    """The `restore_ambience` job: join the segments' sound and store it on the clip. Fails
    (never retried) when no segment has sound. When the scene keeps its ambience and the
    clip is current, the render goes to draft; a completed episode is left as it is."""
    if job.target_id is None:
        return
    project, scene, clip = await load_clip(session, job.target_id, for_update=False)
    if clip.ambience_path is not None:
        return
    paths = await segment_files(session, clip.id)
    await session.commit()

    relative_path = await write_ambience(
        storage,
        project_id=project.id,
        scene_id=scene.id,
        version=clip.version,
        segment_paths=paths,
    )
    if relative_path is None:
        raise JobFailed(
            "The clip's segments have no sound; there is no ambience to restore.",
            {"clip_id": str(clip.id)},
        )

    project, scene, clip = await load_clip(session, job.target_id, for_update=True)
    if clip.ambience_path is not None:
        return
    clip.ambience_path = relative_path
    if clip.is_current and effective_ambient_mode(project, scene) is AmbientMode.keep:
        try:
            apply_ambience_change(project)
        except InvalidTransitionError:
            logger.info("Ambience restored on a frozen scene; its render is left as it is")
