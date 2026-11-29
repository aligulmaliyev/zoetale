"""M37 C: a clip check that catches someone walking in, and what is done about it
(`plans/milestones/M37/M37-decisions.md` 9-11): frames only up to the cut point, an `intruder` from
the
people counts, "Use the clean part" (free) when it covers the scene, and quality mode's
one automatic repair: reserved, never twice for one clip version, never past the budget,
never without quality mode."""

import asyncio
import itertools
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, QualityMode
from app.db.models.asset import VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import InvalidTransitionError
from app.media.clip_frames import check_frame_seconds
from app.providers.base import ClipReview
from app.services import clip_review
from app.services.clip_repair import (
    can_use_clean_part,
    intruder_frame,
    queue_auto_repair,
    queue_clean_part,
)
from app.services.project_loading import get_project
from app.services.spending import reserved_by_series
from app.storage.local import LocalStorage, clip_path, image_path
from app.workers.trim_clip_handler import run_trim_clip_job
from tests.factories import (
    add_character,
    add_clip,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_series,
)
from tests.fakes.providers import FakeTextProvider, FakeVideoProvider, tiny_mp4, tiny_png
from tests.integration.series_support import save
from tests.integration.test_spending import _context

INTRUDER_AT_FRAME_2 = [1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2]


@pytest.fixture(scope="module")
def six_seconds() -> bytes:
    return asyncio.run(tiny_mp4(6.0))


async def _jobs(session: AsyncSession, project: Project, job_type: JobType) -> list[Job]:
    return list(
        await session.scalars(
            select(Job).where(Job.project_id == project.id, Job.job_type == job_type)
        )
    )


async def _episode(
    session: AsyncSession,
    storage: LocalStorage,
    video: bytes,
    *,
    limit: str | None = None,
    quality: QualityMode = QualityMode.on,
) -> tuple[Project, VideoClipAsset]:
    """An episode at Animation: one scene (5 s of approved speech, a 5.3 s scene) whose
    current AI clip (6 s, a file on disk) waits for review."""
    series = make_series()
    series.quality_mode = quality
    if limit is not None:
        series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.animation)
    scene = add_scene(episode)
    scene.motion_prompt = "Ada waves."
    add_image(scene, ContentStatus.approved)
    add_line_audio(add_line(scene, ada), ContentStatus.approved).duration_ms = 5000
    clip = add_clip(scene, ContentStatus.pending_approval, target_duration_ms=5300)
    await save(session, series, episode)
    image = scene.current_image
    assert image is not None
    image.file_path = image_path(episode.id, scene.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png(64, 36))
    clip.file_path = clip_path(episode.id, scene.id, clip.version)
    clip.duration_ms = 6000
    await storage.write_bytes(clip.file_path, video)
    await session.flush()
    return episode, clip


async def _check(
    session: AsyncSession, storage: LocalStorage, episode: Project, clip: VideoClipAsset
) -> Job:
    locked = await get_project(session, episode.id, for_update=True)
    job = await clip_review.queue_clip_review(
        session,
        locked,
        locked.scenes[0],
        clip,
        estimator=_context(FakeVideoProvider(b"")).estimator,
    )
    assert job is not None
    return job


def test_frames_stop_at_the_cut_point() -> None:
    times = check_frame_seconds(6000, 5300, step_seconds=0.5, max_frames=17)
    assert times[0] == 0.0 and times[-1] == 5.3
    assert all(later - earlier <= 0.5 for earlier, later in itertools.pairwise(times))
    # A long cut spreads at most 17 frames over it.
    assert len(check_frame_seconds(20000, 20000, step_seconds=0.5, max_frames=17)) == 17


def test_an_intruder_is_the_first_frame_with_more_people() -> None:
    assert intruder_frame([1, 1, 2, 1], [], is_entrance_asked=False) == 2
    assert intruder_frame([1, 1, 1], [], is_entrance_asked=False) is None
    # Someone asked to walk in is not an intruder; one the model named still is.
    assert intruder_frame([1, 2, 2], [], is_entrance_asked=True) is None
    assert intruder_frame([1, 2, 2], [4], is_entrance_asked=True) == 4


def test_the_check_records_the_intruder_and_the_clean_part() -> None:
    job = Job(id=uuid.uuid4())
    frames = [(index * 0.5, f"f{index}.jpg") for index in range(12)]
    stored = clip_review.stored_review(
        job, ClipReview(people_counts=INTRUDER_AT_FRAME_2), frames, 5300
    )
    (issue,) = stored["issues"]
    assert (issue["code"], issue["severity"], issue["frame"]) == ("intruder", "major", 2)
    assert (stored["intruder_seconds"], stored["clean_ms"], stored["cut_ms"]) == (1.0, 500, 5300)


async def test_a_late_intruder_offers_the_clean_part_and_cuts_it_free(
    db_session: AsyncSession, storage: LocalStorage, six_seconds: bytes
) -> None:
    episode, clip = await _episode(db_session, storage, six_seconds)
    check = await _check(db_session, storage, episode, clip)
    # Someone walks in at the last frame (5.3 s): the clean part is 5 s, which covers the
    # 5.3 s scene slowed by at most 1.15.
    text = FakeTextProvider(people_counts=[1] * 11 + [2])
    await clip_review.review_clip(
        db_session,
        check,
        text_provider=text,
        storage=storage,
        repair_context=_context(FakeVideoProvider(b"")),
    )
    assert clip.review is not None and clip.review["clean_ms"] == 5000
    assert can_use_clean_part(clip, 1.15)
    # No paid repair: the clean part is enough.
    assert await _jobs(db_session, episode, JobType.generate_clip) == []

    locked = await get_project(db_session, episode.id, for_update=True)
    job = await queue_clean_part(db_session, locked, locked.scenes[0], clip, max_slowdown=1.15)
    assert job.job_type is JobType.trim_clip and job.target_id is not None
    await run_trim_clip_job(
        db_session, job.target_id, source_clip_id=clip.id, trim_ms=5000, storage=storage
    )
    trimmed = await db_session.get(VideoClipAsset, job.target_id, populate_existing=True)
    assert trimmed is not None and trimmed.status is ContentStatus.pending_approval
    assert trimmed.duration_ms is not None and 4900 <= trimmed.duration_ms <= 5100
    assert trimmed.estimated_cost_usd == 0


async def test_an_early_intruder_is_repaired_once_reserved_in_quality_mode(
    db_session: AsyncSession, storage: LocalStorage, six_seconds: bytes
) -> None:
    episode, clip = await _episode(db_session, storage, six_seconds, limit="5.00")
    check = await _check(db_session, storage, episode, clip)
    text = FakeTextProvider(people_counts=INTRUDER_AT_FRAME_2)
    context = _context(FakeVideoProvider(b""))
    await clip_review.review_clip(
        db_session, check, text_provider=text, storage=storage, repair_context=context
    )

    (repair,) = await _jobs(db_session, episode, JobType.generate_clip)
    assert repair.payload["repair_of"] == str(clip.id)
    assert repair.estimated_cost_usd is not None and repair.estimated_cost_usd > 0
    assert clip.review is not None and clip.review["auto_repair_job_id"] == str(repair.id)
    assert episode.series_id is not None
    assert await reserved_by_series(db_session, episode.series_id) >= repair.estimated_cost_usd

    # The clean part (0.5 s) is too short to use.
    locked = await get_project(db_session, episode.id, for_update=True)
    with pytest.raises(InvalidTransitionError):
        await queue_clean_part(db_session, locked, locked.scenes[0], clip, max_slowdown=1.15)

    # Never twice for one clip version: a rerun of the check, or the repair asked again.
    await clip_review.review_clip(
        db_session, check, text_provider=text, storage=storage, repair_context=context
    )
    assert await queue_auto_repair(db_session, locked, locked.scenes[0], clip, context) is None
    assert len(await _jobs(db_session, episode, JobType.generate_clip)) == 1

    # The repair's own check never repairs again; it points to the camera move.
    repaired = locked.scenes[0].current_clip
    assert repaired is not None and repaired.id == repair.target_id
    repaired.review = {"intruder_frame": 2, "clean_ms": 500, "issues": []}
    assert await queue_auto_repair(db_session, locked, locked.scenes[0], repaired, context) == {
        "fallback": "camera"
    }
    assert len(await _jobs(db_session, episode, JobType.generate_clip)) == 1


async def test_never_past_the_budget(
    db_session: AsyncSession, storage: LocalStorage, six_seconds: bytes
) -> None:
    episode, clip = await _episode(db_session, storage, six_seconds)
    check = await _check(db_session, storage, episode, clip)
    # The check is reserved; what is left of the limit is less than a clip ($0.30).
    assert episode.series is not None
    episode.series.spending_limit_usd = Decimal("0.05")
    await db_session.flush()
    context = _context(FakeVideoProvider(b""))
    await clip_review.review_clip(
        db_session,
        check,
        text_provider=FakeTextProvider(people_counts=INTRUDER_AT_FRAME_2),
        storage=storage,
        repair_context=context,
    )
    assert clip.review is not None and clip.review["auto_repair_skipped"] == "budget"
    assert await _jobs(db_session, episode, JobType.generate_clip) == []


async def test_never_without_quality_mode(
    db_session: AsyncSession, storage: LocalStorage, six_seconds: bytes
) -> None:
    episode, clip = await _episode(db_session, storage, six_seconds, quality=QualityMode.off)
    check = await _check(db_session, storage, episode, clip)
    await clip_review.review_clip(
        db_session,
        check,
        text_provider=FakeTextProvider(people_counts=INTRUDER_AT_FRAME_2),
        storage=storage,
        repair_context=_context(FakeVideoProvider(b"")),
    )
    assert clip.review is not None and clip.review["intruder_frame"] == 2
    assert "auto_repair_job_id" not in clip.review and "auto_repair_skipped" not in clip.review
    assert await _jobs(db_session, episode, JobType.generate_clip) == []
