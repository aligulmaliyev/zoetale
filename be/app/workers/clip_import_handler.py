"""The `import_clip` job (own media): a video the user uploaded for a scene becomes the
clip version. ffprobe checks that it plays and lasts long enough for the scene (trimmed, or
slowed by at most VIDEO_MAX_SLOWDOWN); ffmpeg fits it into the clip size, video only, and
keeps its sound as the clip's ambience, at the reference loudness like a generated sound.
A file that does not play or is too short fails the
job for good with the reason (`JobFailed`). Free: no provider call.
"""

import logging
import math
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.db.models.asset import VideoClipAsset
from app.errors import FfmpegError, JobFailed
from app.media.ffmpeg import (
    VIDEO_SIZES_PX,
    AmbienceSegment,
    build_import_clip_arguments,
    run_ffmpeg,
)
from app.media.inputs import MediaInput
from app.media.loudness import LoudnessTargets
from app.media.probe import probe_duration_ms, probe_has_audio
from app.services.ambience_service import AMBIENCE_REFERENCE, write_normalized_ambience
from app.services.animation_service import AnimationSettings
from app.services.clip_planning import covers_duration
from app.services.project_loading import get_scene
from app.services.project_settings import effective_settings
from app.services.state_machine import set_asset_status
from app.storage.local import (
    LocalStorage,
    clip_ambience_path,
    clip_path,
    clip_upload_path,
    scratch_file,
)
from app.workers.video_handler import FFMPEG_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


async def run_import_clip_job(
    session: AsyncSession,
    clip_id: uuid.UUID,
    *,
    storage: LocalStorage,
    animation: AnimationSettings,
    reference: LoudnessTargets = AMBIENCE_REFERENCE,
) -> None:
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    project, scene = await get_scene(session, clip.scene_id)
    settings = effective_settings(project)
    project_id, scene_id, version = project.id, scene.id, clip.version
    needed_ms = clip.target_duration_ms
    width_px, height_px = VIDEO_SIZES_PX[clip.resolution.value][settings.aspect_ratio]
    upload = storage.media_input(clip_upload_path(project_id, scene_id, version))
    await session.commit()

    try:
        source_ms = await probe_duration_ms(upload, stream="v:0")
    except (FfmpegError, ValueError):
        raise JobFailed(
            "The uploaded file is not a video that can be played; upload an MP4, MOV, or WEBM.",
            {"reason": "unreadable"},
        ) from None
    seconds = max(1, source_ms // 1000)
    if not covers_duration([seconds], needed_ms, max_slowdown=animation.max_slowdown):
        shortest = math.ceil(needed_ms / 1000 / animation.max_slowdown)
        raise JobFailed(
            f"The video lasts {source_ms / 1000:.1f} s; this scene needs at least {shortest} s.",
            {"reason": "too_short", "duration_ms": source_ms, "needed_ms": needed_ms},
        )

    relative_path = clip_path(project_id, scene_id, version)
    async with storage.job_workspace() as work:
        partial = scratch_file(work, relative_path)
        await run_ffmpeg(
            build_import_clip_arguments(
                input_path=upload, output_path=partial, width_px=width_px, height_px=height_px
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        duration_ms = await probe_duration_ms(partial, stream="v:0")
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(partial, relative_path)
    ambience_path = await _ambience_or_none(
        storage, upload, project_id, scene_id, version, duration_ms, reference
    )

    project, _ = await get_scene(session, scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    clip.file_path = relative_path
    clip.duration_ms = duration_ms
    clip.segment_seconds = [seconds]
    clip.ambience_path = ambience_path
    set_asset_status(project, clip, ContentStatus.pending_approval)


async def _ambience_or_none(
    storage: LocalStorage,
    source: MediaInput,
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    version: int,
    duration_ms: int,
    reference: LoudnessTargets,
) -> str | None:
    """The upload's own sound as the clip's ambience, at the reference loudness; a video
    without sound has none, and a failure here leaves the clip without ambience rather than
    failing it."""
    if not await probe_has_audio(source):
        return None
    relative_path = clip_ambience_path(project_id, scene_id, version)
    try:
        await write_normalized_ambience(
            storage,
            segments=[AmbienceSegment(path=source, duration_ms=duration_ms, has_audio=True)],
            relative_path=relative_path,
            reference=reference,
        )
    except FfmpegError:
        logger.warning("The uploaded clip's sound could not be kept", exc_info=True)
        return None
    return relative_path
