"""M33 Q5 money rules: a finished clip's check is reserved within the series budget and
skipped past it, and the check never starts a clip (`plans/milestones/M33/M33-decisions.md` 14)."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.providers.base import ClipIssue
from app.services import clip_review
from app.services.project_loading import get_project
from app.services.spending import clip_review_estimate
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage
from app.workers.video_handler import run_clip_job
from tests.factories import add_cartoon_scene, add_character, add_clip, make_episode, make_series
from tests.fakes.providers import (
    FAKE_VIDEO_PRICING,
    FakeTextProvider,
    FakeVideoProvider,
    tiny_mp4,
)
from tests.integration.series_support import save
from tests.integration.test_clip_generation import (
    ANIMATION,
    animated_project,
    clip_of,
    queue,
)
from tests.integration.test_spending import PRICED

HAND = ClipIssue(
    code="anatomy", detail="The left hand grows a sixth finger.", severity="major", frame=9
)


@pytest.fixture(scope="module")
def video_bytes() -> bytes:
    return asyncio.run(tiny_mp4())


async def _jobs(db_session: AsyncSession, project: Project, job_type: JobType) -> list[Job]:
    return list(
        await db_session.scalars(
            select(Job).where(Job.project_id == project.id, Job.job_type == job_type)
        )
    )


async def test_a_finished_clip_is_checked_once_and_never_made_again(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    provider = FakeVideoProvider(video=video_bytes)
    project = await animated_project(db_session, storage, audio_ms=5000)
    clip_job = await queue(db_session, project, provider, "0.30")
    assert clip_job.target_id is not None

    await run_clip_job(
        db_session,
        clip_job.id,
        clip_job.target_id,
        video_providers=VideoProviders.only(provider),
        storage=storage,
        animation=ANIMATION,
        pricing=FAKE_VIDEO_PRICING,
        review_estimator=PRICED,
    )
    await db_session.flush()

    (check,) = await _jobs(db_session, project, JobType.review_clip)
    assert check.target_id == clip_job.target_id
    assert check.estimated_cost_usd == clip_review_estimate(PRICED) > 0

    text = FakeTextProvider(clip_issues=[HAND])
    await clip_review.review_clip(db_session, check, text_provider=text, storage=storage)
    await db_session.flush()

    clip = await clip_of(db_session, clip_job)
    assert clip.status is ContentStatus.pending_approval
    assert clip.review is not None
    (issue,) = clip.review["issues"]
    # The frame number is kept within the frames sent (M37: every 0.5 s up to the cut).
    last = len(clip.review["frames"]) - 1
    assert (issue["code"], issue["frame"]) == ("anatomy", min(9, last))
    assert all(storage.resolve(frame["file_path"]).is_file() for frame in clip.review["frames"])

    # A rerun does nothing; the check never starts a clip or queues one.
    await clip_review.review_clip(db_session, check, text_provider=text, storage=storage)
    assert [call["format"] for call in text.calls] == ["clip_review"]
    assert len(provider.starts) == 1
    assert len(await _jobs(db_session, project, JobType.generate_clip)) == 1


async def test_a_clip_check_is_reserved_within_the_budget_and_skipped_past_it(
    db_session: AsyncSession,
) -> None:
    series = make_series()
    series.spending_limit_usd = Decimal(0)
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.animation)
    scene = add_cartoon_scene(episode, [ada])
    clip = add_clip(scene, ContentStatus.pending_approval)
    await save(db_session, series, episode)
    project = await get_project(db_session, episode.id, for_update=True)

    assert (
        await clip_review.queue_clip_review(db_session, project, scene, clip, estimator=PRICED)
        is None
    )
    assert clip.review == {"skipped": "budget"}
    assert await _jobs(db_session, episode, JobType.review_clip) == []

    series.spending_limit_usd = Decimal(5)
    job = await clip_review.queue_clip_review(db_session, project, scene, clip, estimator=PRICED)
    assert job is not None and job.estimated_cost_usd == clip_review_estimate(PRICED)
    assert clip.review == {"job_id": str(job.id)}
