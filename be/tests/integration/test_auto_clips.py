"""M36: clips started as soon as a scene's image and speech are approved (opt-in):
reserved within the series budget, skipped past it, never twice for one scene version,
and, for a narration project, never past the total the user saw when switching it on."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import CostChangedError, InvalidInputError
from app.services.animation_service import queue_clips
from app.services.auto_clips import set_project_auto_clips, start_ready_clips
from app.services.job_service import claim_next_job
from app.services.project_loading import get_project
from app.services.spending import reserved_by_series
from app.services.state_machine import set_asset_status
from app.services.voiceover_service import approve_line, approve_scene_audio
from app.storage.local import LocalStorage, image_path
from tests.factories import (
    add_audio,
    add_character,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeVideoProvider, tiny_png
from tests.integration.series_support import save
from tests.integration.test_spending import _context


async def _jobs(session: AsyncSession, project: Project, job_type: JobType) -> list[Job]:
    return list(
        await session.scalars(
            select(Job).where(Job.project_id == project.id, Job.job_type == job_type)
        )
    )


async def _episode(
    session: AsyncSession,
    storage: LocalStorage,
    *,
    limit: str | None,
    is_auto: bool = True,
    motion_prompt: str = "Ada waves.",
) -> tuple[Project, uuid.UUID]:
    """An episode at Storyboard: one scene with an approved image and one line whose 5 s
    audio waits for review (a $0.30 clip at the fake's prices)."""
    series = make_series()
    series.auto_start_clips = is_auto
    if limit is not None:
        series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.storyboard)
    scene = add_scene(episode)
    scene.motion_prompt = motion_prompt
    add_image(scene, ContentStatus.approved)
    line = add_line(scene, ada)
    add_line_audio(line, ContentStatus.pending_approval).duration_ms = 5000
    await save(session, series, episode)
    image = scene.current_image
    assert image is not None
    image.file_path = image_path(episode.id, scene.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await session.flush()
    return episode, line.id


async def test_approving_the_last_speech_queues_the_clip_reserved(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, line_id = await _episode(db_session, storage, limit="1.00")
    context = _context(FakeVideoProvider(video=b""))

    await approve_line(db_session, line_id, clip_context=context)

    (job,) = await _jobs(db_session, episode, JobType.generate_clip)
    assert job.payload["is_automatic"] is True
    assert job.estimated_cost_usd == Decimal("0.3000")
    assert episode.series_id is not None
    assert await reserved_by_series(db_session, episode.series_id) == Decimal("0.3000")


async def test_never_twice_for_one_image_and_speech(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, line_id = await _episode(db_session, storage, limit=None)
    context = _context(FakeVideoProvider(video=b""))
    await approve_line(db_session, line_id, clip_context=context)
    locked = await get_project(db_session, episode.id, for_update=True)
    scene = locked.scenes[0]

    # While it is made, and after it failed (the user regenerates by hand), nothing more.
    assert await start_ready_clips(db_session, locked, [scene], context) == []
    clip = scene.current_clip
    assert clip is not None
    set_asset_status(locked, clip, ContentStatus.failed)
    assert await start_ready_clips(db_session, locked, [scene], context) == []

    assert len(await _jobs(db_session, episode, JobType.generate_clip)) == 1


async def test_past_the_series_limit_the_approval_goes_on_without_a_clip(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, line_id = await _episode(db_session, storage, limit="0.25")
    context = _context(FakeVideoProvider(video=b""))

    _, scene, _ = await approve_line(db_session, line_id, clip_context=context)

    assert await _jobs(db_session, episode, JobType.generate_clip) == []
    assert scene.current_clip is None
    assert scene.lines[0].current_audio is not None
    assert scene.lines[0].current_audio.status is ContentStatus.approved


async def test_switched_off_nothing_is_queued(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, line_id = await _episode(db_session, storage, limit=None, is_auto=False)

    await approve_line(db_session, line_id, clip_context=_context(FakeVideoProvider(video=b"")))

    assert await _jobs(db_session, episode, JobType.generate_clip) == []


async def test_an_empty_motion_prompt_is_written_first(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, line_id = await _episode(db_session, storage, limit=None, motion_prompt="")

    await approve_line(db_session, line_id, clip_context=_context(FakeVideoProvider(video=b"")))

    assert await _jobs(db_session, episode, JobType.generate_clip) == []
    (job,) = await _jobs(db_session, episode, JobType.generate_motion_prompts)
    assert job.payload["start_clip"] is True


# --- Narration: the total the user saw ------------------------------------------------------


async def _narration(session: AsyncSession, storage: LocalStorage, scenes: int) -> Project:
    """A narration project at Storyboard whose scenes have approved images and 5 s audio
    waiting for review (a $0.30 clip each)."""
    project = make_project(ProjectStage.storyboard)
    for _ in range(scenes):
        scene = add_scene(project)
        scene.motion_prompt = "A spring flows."
        add_image(scene, ContentStatus.approved)
        add_audio(scene, ContentStatus.pending_approval).duration_ms = 5000
    session.add(project)
    await session.flush()
    for scene in project.scenes:
        image = scene.current_image
        assert image is not None
        image.file_path = image_path(project.id, scene.id, 1, "image/png")
        await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await session.flush()
    return project


async def test_narration_needs_the_total_the_user_saw(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _narration(db_session, storage, 2)
    locked = await get_project(db_session, project.id, for_update=True)
    context = _context(FakeVideoProvider(video=b""))

    with pytest.raises(CostChangedError):
        await set_project_auto_clips(
            db_session, locked, context, is_enabled=True, expected_cost_usd=Decimal("0.30")
        )
    with pytest.raises(InvalidInputError):
        await set_project_auto_clips(
            db_session, locked, context, is_enabled=True, expected_cost_usd=None
        )
    assert locked.auto_start_clips is False


async def test_narration_clips_stop_at_the_total_the_user_saw(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _narration(db_session, storage, 2)
    context = _context(FakeVideoProvider(video=b""))
    locked = await get_project(db_session, project.id, for_update=True)
    await set_project_auto_clips(
        db_session, locked, context, is_enabled=True, expected_cost_usd=Decimal("0.60")
    )
    # Something else spent part of it meanwhile: only $0.40 is left for two $0.30 clips.
    locked = await get_project(db_session, project.id, for_update=True)
    locked.auto_clips_remaining_usd = Decimal("0.40")
    await db_session.commit()

    for scene in project.scenes:
        await approve_scene_audio(db_session, scene.id, clip_context=context)

    (job,) = await _jobs(db_session, project, JobType.generate_clip)
    assert job.payload["is_automatic"] is True
    refreshed = await get_project(db_session, project.id)
    assert refreshed.auto_clips_remaining_usd == Decimal("0.1000")


async def test_an_episode_follows_its_series(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, _ = await _episode(db_session, storage, limit=None)
    locked = await get_project(db_session, episode.id, for_update=True)

    with pytest.raises(InvalidInputError):
        await set_project_auto_clips(
            db_session,
            locked,
            _context(FakeVideoProvider(video=b"")),
            is_enabled=True,
            expected_cost_usd=Decimal("0.30"),
        )


async def test_clips_queued_together_start_in_scene_order(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _narration(db_session, storage, 3)
    project.stage = ProjectStage.animation
    for scene in project.scenes:
        audio = scene.current_audio
        assert audio is not None
        audio.status = ContentStatus.approved
    await db_session.flush()
    locked = await get_project(db_session, project.id, for_update=True)

    jobs = await queue_clips(
        db_session,
        locked,
        _context(FakeVideoProvider(video=b"")),
        include_existing=False,
        expected_cost_usd=Decimal("0.90"),
    )

    by_clip = {job.target_id: job for job in jobs}
    # One user's jobs, all at once: above the default per-user limit (M38).
    claimed = [await claim_next_job(db_session, default_job_concurrency=len(jobs)) for _ in jobs]
    scene_of = {
        scene.current_clip.id: scene.position
        for scene in locked.scenes
        if scene.current_clip is not None
    }
    assert [scene_of[job.target_id] for job in claimed if job is not None and job.target_id] == [
        0,
        1,
        2,
    ]
    assert set(by_clip) == set(scene_of)
