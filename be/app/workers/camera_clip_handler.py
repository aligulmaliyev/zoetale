"""The `make_camera_clip` job (budget mode): a free clip drawn from the scene's approved
still with a slow camera move (ffmpeg), instead of a paid video generation.

The clip covers the scene length it was planned for; it has no sound of its own (no
ambience). Like every handler it holds no lock during ffmpeg and does nothing when its clip
is no longer generating.
"""

import math
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.db.models.asset import VideoClipAsset
from app.media.ffmpeg import (
    RENDER_FPS,
    VIDEO_SIZES_PX,
    build_camera_clip_arguments,
    camera_motion_for,
    run_ffmpeg,
)
from app.media.probe import probe_duration_ms
from app.services.project_loading import get_scene
from app.services.project_settings import effective_settings
from app.services.state_machine import set_asset_status
from app.storage.local import LocalStorage, clip_path, scratch_file
from app.workers.video_handler import FFMPEG_TIMEOUT_SECONDS, first_image_path


async def run_camera_clip_job(
    session: AsyncSession, clip_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    project, scene = await get_scene(session, clip.scene_id)
    settings = effective_settings(project)
    image_file = await first_image_path(session, clip)
    width_px, height_px = VIDEO_SIZES_PX[clip.resolution.value][settings.aspect_ratio]
    frame_count = max(1, math.ceil(clip.target_duration_ms * RENDER_FPS / 1000))
    motion = camera_motion_for(scene.position)
    relative_path = clip_path(project.id, scene.id, clip.version)
    scene_id = scene.id
    await session.commit()

    async with storage.job_workspace() as work:
        # A still looped by the image2 demuxer: fetched (`storage/media_access.py`).
        image_path = await storage.fetch_to_tmp(image_file, work)
        temporary = scratch_file(work, relative_path)
        await run_ffmpeg(
            build_camera_clip_arguments(
                image_path=image_path,
                output_path=temporary,
                width_px=width_px,
                height_px=height_px,
                frame_count=frame_count,
                motion=motion,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        duration_ms = await probe_duration_ms(temporary, stream="v:0")
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(temporary, relative_path)

    project, _ = await get_scene(session, scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    clip.file_path = relative_path
    clip.duration_ms = duration_ms
    clip.ambience_path = None
    set_asset_status(project, clip, ContentStatus.pending_approval)
