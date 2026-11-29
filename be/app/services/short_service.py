"""Vertical shorts (§8 "Shorts"): chosen scenes of a project's finished render, cut and
reframed for 9:16 with word-by-word captions by a free `render_short` job.

A short needs a render that recorded its scene timeline (renders made before cannot be
cut: render again). Shorts are not versioned and change nothing else; a short being made
cannot be deleted.
"""

import asyncio
import uuid
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ShortFraming
from app.db.models.asset import RenderAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.short import ShortVideo
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.media.captions import build_highlight_ass
from app.media.end_card import END_CARD_FILE_NAME, make_end_card
from app.media.ffmpeg import VIDEO_SIZES_PX, build_short_arguments, run_ffmpeg
from app.media.probe import probe_duration_ms
from app.media.short_captions import cues_for_ranges
from app.media.subtitles import parse_srt
from app.services.entitlements import owner_has_end_card
from app.services.job_service import create_job
from app.services.project_loading import get_project
from app.services.project_settings import effective_settings
from app.services.state_machine import set_short_status
from app.storage.local import LocalStorage, short_path

CAPTIONS_FILE_NAME = "captions.ass"
OUTPUT_FILE_NAME = "short.mp4"
SHORT_TIMEOUT_SECONDS = 900.0


def _usable_render(project: Project) -> RenderAsset:
    render = project.current_render
    if (
        render is None
        or render.file_path is None
        or render.status not in (ContentStatus.pending_approval, ContentStatus.approved)
    ):
        raise InvalidTransitionError(
            "Render the video first: shorts are cut from it.",
            details={"project_id": str(project.id), "reason": "no_render"},
        )
    if not render.scene_timeline:
        raise InvalidTransitionError(
            "This render is older than shorts; render the video again to cut shorts from it.",
            details={"project_id": str(project.id), "reason": "no_timeline"},
        )
    return render


def ranges_for(render: RenderAsset, scene_ids: Sequence[uuid.UUID]) -> list[tuple[int, int]]:
    """The chosen scenes' time ranges in the render, in the render's order; 422 for a scene
    the render does not have."""
    timeline = render.scene_timeline or []
    known = {str(item["scene_id"]): item for item in timeline}
    wanted = {str(scene_id) for scene_id in scene_ids}
    if not wanted or not wanted <= known.keys():
        raise InvalidInputError(
            "Choose scenes of the rendered video.", {"scene_ids": sorted(wanted - known.keys())}
        )
    return [
        (int(item["start_ms"]), int(item["end_ms"]))
        for item in timeline
        if str(item["scene_id"]) in wanted
    ]


async def queue_short(
    session: AsyncSession,
    project: Project,
    *,
    scene_ids: Sequence[uuid.UUID],
    framing: ShortFraming,
    has_captions: bool,
) -> Job:
    """A new short of the chosen scenes (free); commits. 409 without a finished render that
    recorded its timeline; 422 for scenes it does not have."""
    render = _usable_render(project)
    ranges_for(render, scene_ids)
    short = ShortVideo(
        project_id=project.id,
        render_id=render.id,
        scene_ids=[str(scene_id) for scene_id in scene_ids],
        framing=framing,
        has_captions=has_captions,
        # M45: decided now, kept on the short.
        has_end_card=await owner_has_end_card(session, project.owner_id),
    )
    session.add(short)
    await session.flush()
    set_short_status(short, ContentStatus.generating)
    job = create_job(session, project, JobType.render_short, target_id=short.id)
    await session.commit()
    return job


async def list_shorts(session: AsyncSession, project_id: uuid.UUID) -> list[ShortVideo]:
    project = await get_project(session, project_id)
    return list(
        await session.scalars(
            select(ShortVideo)
            .where(ShortVideo.project_id == project.id)
            .order_by(ShortVideo.created_at.desc())
        )
    )


async def get_short(session: AsyncSession, short_id: uuid.UUID) -> tuple[Project, ShortVideo]:
    """The short and its project (404 for another user's, like a missing one)."""
    short = await session.get(ShortVideo, short_id, populate_existing=True)
    if short is None:
        raise NotFoundError("Short not found.", {"short_id": str(short_id)})
    try:
        project = await get_project(session, short.project_id)
    except NotFoundError:
        raise NotFoundError("Short not found.", {"short_id": str(short_id)}) from None
    return project, short


async def delete_short(
    session: AsyncSession, short_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete a short and its file; 409 while it is being made."""
    _, short = await get_short(session, short_id)
    if short.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "Wait until the short is made, then delete it.", details={"short_id": str(short_id)}
        )
    file_path = short.file_path
    await session.delete(short)
    await session.commit()
    if file_path is not None:
        await storage.remove_file(file_path)


async def make_short(session: AsyncSession, short_id: uuid.UUID, *, storage: LocalStorage) -> None:
    """The `render_short` job: cut, reframe, caption, and publish; the runner commits."""
    short = await session.get(ShortVideo, short_id, populate_existing=True)
    if short is None or short.status is not ContentStatus.generating:
        return
    project = await get_project(session, short.project_id)
    render = await session.get(RenderAsset, short.render_id) if short.render_id else None
    if render is None or render.file_path is None or not render.scene_timeline:
        raise InvalidTransitionError("The render this short is cut from is gone.", details={})
    ranges = ranges_for(render, [uuid.UUID(str(item)) for item in short.scene_ids])
    settings = effective_settings(project)
    width_px, height_px = VIDEO_SIZES_PX[settings.video_resolution.value]["9:16"]
    render_file = storage.media_input(render.file_path)
    subtitle_text = (
        (await storage.read_bytes(render.subtitle_path)).decode("utf-8")
        if short.has_captions and render.subtitle_path
        else ""
    )
    framing = short.framing
    has_end_card = short.has_end_card
    project_id = project.id
    await session.commit()

    async with storage.job_workspace() as tmp_dir:
        cues = cues_for_ranges(parse_srt(subtitle_text) if subtitle_text else [], ranges)
        captions_file_name: str | None = None
        if cues:
            ass = build_highlight_ass(cues, width_px=width_px, height_px=height_px)
            await asyncio.to_thread((tmp_dir / CAPTIONS_FILE_NAME).write_text, ass, "utf-8")
            captions_file_name = CAPTIONS_FILE_NAME
        end_card = (
            await make_end_card(
                output_path=tmp_dir / END_CARD_FILE_NAME, width_px=width_px, height_px=height_px
            )
            if has_end_card
            else None
        )
        output = tmp_dir / OUTPUT_FILE_NAME
        await run_ffmpeg(
            build_short_arguments(
                render_path=render_file,
                output_path=output,
                ranges_ms=ranges,
                width_px=width_px,
                height_px=height_px,
                framing="blur" if framing is ShortFraming.blur else "crop",
                captions_file_name=captions_file_name,
                end_card_path=end_card,
            ),
            timeout_seconds=SHORT_TIMEOUT_SECONDS,
            cwd=tmp_dir,
        )
        duration_ms = await probe_duration_ms(Path(output))
        relative_path = short_path(project_id, short_id)
        await storage.remove_orphan_file(relative_path)
        await storage.move_into_place(output, relative_path)

    short = await session.get(ShortVideo, short_id, populate_existing=True)
    if short is None or short.status is not ContentStatus.generating:
        return
    short.file_path = relative_path
    short.duration_ms = duration_ms
    set_short_status(short, ContentStatus.pending_approval)
