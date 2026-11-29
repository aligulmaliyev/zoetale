"""M37 "Use the clean part": the `trim_clip` job. It makes its clip version from the
first `trim_ms` of an earlier version (video only; its ambience cut the same), free, with
ffmpeg only. Like every handler it holds no lock during ffmpeg and does nothing when its
clip is no longer generating; the source being gone fails it for good."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.db.models.asset import VideoClipAsset
from app.errors import JobFailed
from app.media.ffmpeg import build_trim_clip_arguments, run_ffmpeg
from app.media.probe import probe_duration_ms
from app.services.project_loading import get_scene
from app.services.state_machine import set_asset_status
from app.storage.local import LocalStorage, clip_ambience_path, clip_path, scratch_file
from app.workers.video_handler import FFMPEG_TIMEOUT_SECONDS


async def run_trim_clip_job(
    session: AsyncSession,
    clip_id: uuid.UUID,
    *,
    source_clip_id: uuid.UUID,
    trim_ms: int,
    storage: LocalStorage,
) -> None:
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    source = await session.get(VideoClipAsset, source_clip_id)
    if source is None or source.file_path is None:
        raise JobFailed("The clip this one was to be cut from is gone.")
    project, scene = await get_scene(session, clip.scene_id)
    project_id, scene_id, version = project.id, scene.id, clip.version
    source_file, source_ambience = source.file_path, source.ambience_path
    video_path = clip_path(project_id, scene_id, version)
    ambience_path = clip_ambience_path(project_id, scene_id, version) if source_ambience else None
    await session.commit()

    outputs = [(source_file, video_path, False)]
    if source_ambience is not None and ambience_path is not None:
        outputs.append((source_ambience, ambience_path, True))
    async with storage.job_workspace() as work:
        for source_path, relative_path, is_audio in outputs:
            temporary = scratch_file(work, relative_path, ".m4a" if is_audio else ".mp4")
            await run_ffmpeg(
                build_trim_clip_arguments(
                    video_path=storage.media_input(source_path),
                    output_path=temporary,
                    duration_ms=trim_ms,
                    is_audio=is_audio,
                ),
                timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
            )
            if not is_audio:
                duration_ms = await probe_duration_ms(temporary, stream="v:0")
            await storage.remove_orphan_file(relative_path)
            await storage.move_into_place(temporary, relative_path)

    project, _ = await get_scene(session, scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, clip_id, populate_existing=True)
    if clip is None or clip.status is not ContentStatus.generating:
        return
    clip.file_path = video_path
    clip.duration_ms = duration_ms
    clip.ambience_path = ambience_path
    set_asset_status(project, clip, ContentStatus.pending_approval)
