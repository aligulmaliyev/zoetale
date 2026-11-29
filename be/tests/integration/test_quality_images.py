"""M33 Q3 money rules: an automatic image fix is reserved within the series budget, queued at
most once per version (a rerun of the check never queues another), never while quality mode
is off; two candidates are reserved as two images (`plans/milestones/M33/M33-decisions.md` 9-10)."""

from dataclasses import replace
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, QualityMode
from app.db.models.asset import ImageAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.providers.base import ImageIssue
from app.services import image_review, storyboard_service
from app.services.spending import image_review_estimate, scene_image_estimate
from app.storage.local import LocalStorage, image_path
from app.workers.handlers import JobContext, handle_generate_image, handle_review_scene_image
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    make_episode,
    make_series,
)
from tests.fakes.providers import FakeTextProvider, tiny_png
from tests.integration.series_support import save
from tests.integration.test_spending import PRICED

MAJOR = [ImageIssue(code="anatomy", detail="Six fingers on the raised hand.", severity="major")]


async def _episode_image(
    db_session: AsyncSession,
    storage: LocalStorage,
    *,
    limit: Decimal = Decimal(5),
    quality_mode: QualityMode = QualityMode.on,
    image_candidates: int = 1,
) -> tuple[Project, Scene, ImageAsset]:
    series = make_series()
    series.spending_limit_usd = limit
    series.quality_mode = quality_mode
    series.image_candidates = image_candidates
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.storyboard)
    scene = add_cartoon_scene(episode, [ada])
    add_line(scene, ada)
    image = add_image(scene, ContentStatus.pending_approval)
    await save(db_session, series, episode)
    image.file_path = image_path(episode.id, scene.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()
    return episode, scene, image


def _context(job_context: JobContext, issues: list[ImageIssue]) -> JobContext:
    return replace(
        job_context, text_provider=FakeTextProvider(image_issues=issues), cost_estimator=PRICED
    )


async def _check(
    db_session: AsyncSession,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    context: JobContext,
    *,
    is_auto_fix: bool = False,
) -> Job:
    job = await image_review.queue_review(
        db_session, project, scene, image, estimator=PRICED, is_auto_fix=is_auto_fix
    )
    assert job is not None
    await db_session.flush()
    await handle_review_scene_image(db_session, job, context)
    # The runner commits what the handler saved.
    await db_session.flush()
    return job


async def _image_jobs(db_session: AsyncSession, project: Project) -> list[Job]:
    return list(
        await db_session.scalars(
            select(Job).where(Job.project_id == project.id, Job.job_type == JobType.generate_image)
        )
    )


async def test_a_major_issue_queues_one_reserved_fix_and_a_rerun_queues_no_second(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    episode, scene, image = await _episode_image(db_session, storage)
    context = _context(job_context, MAJOR)

    check = await _check(db_session, episode, scene, image, context)

    await db_session.refresh(image)
    assert image.review is not None
    (fix,) = await _image_jobs(db_session, episode)
    assert image.review["auto_fix_job_id"] == str(fix.id)
    assert fix.payload["is_auto_fix"] is True
    assert fix.payload["edit_of"] == str(image.id)
    assert fix.estimated_cost_usd is not None and fix.estimated_cost_usd > 0
    # The fix is a new current version; the checked one stays in the history.
    assert image.status is ContentStatus.draft and not image.is_current

    await handle_review_scene_image(db_session, check, context)
    await db_session.flush()
    assert len(await _image_jobs(db_session, episode)) == 1


async def test_the_check_of_an_automatic_fix_never_fixes_again(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    episode, scene, image = await _episode_image(db_session, storage)

    await _check(db_session, episode, scene, image, _context(job_context, MAJOR), is_auto_fix=True)

    await db_session.refresh(image)
    assert image.review is not None and image.review["is_auto_fix"] is True
    assert "auto_fix_job_id" not in image.review
    assert await _image_jobs(db_session, episode) == []


async def test_with_quality_mode_off_nothing_is_fixed(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    episode, scene, image = await _episode_image(db_session, storage, quality_mode=QualityMode.off)

    await _check(db_session, episode, scene, image, _context(job_context, MAJOR))

    await db_session.refresh(image)
    assert image.review is not None and "auto_fix_job_id" not in image.review
    assert image.status is ContentStatus.pending_approval
    assert await _image_jobs(db_session, episode) == []


async def test_past_the_budget_the_fix_is_skipped_and_recorded(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    # Room for the check (still reserved while it runs), none for the edit.
    limit = image_review_estimate(PRICED) + Decimal("0.001")
    episode, scene, image = await _episode_image(db_session, storage, limit=limit)

    await _check(db_session, episode, scene, image, _context(job_context, MAJOR))

    await db_session.refresh(image)
    assert image.review is not None and image.review["auto_fix_skipped"] == "budget"
    assert image.status is ContentStatus.pending_approval and image.is_current
    assert await _image_jobs(db_session, episode) == []


async def test_two_candidates_are_reserved_as_two_and_both_checked(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    episode, scene, image = await _episode_image(db_session, storage, image_candidates=2)
    image.status = ContentStatus.approved
    await db_session.flush()

    job = await storyboard_service.queue_image_regeneration(
        db_session, episode, scene, estimator=PRICED
    )

    asset = await db_session.get(ImageAsset, job.target_id)
    assert asset is not None
    one = scene_image_estimate(
        PRICED, prompt_chars=len(asset.prompt_snapshot or ""), is_episode=True
    )
    assert job.payload["candidates"] == 2
    assert job.estimated_cost_usd == one * 2
    context = replace(job_context, image_review_enabled=True, cost_estimator=PRICED)
    await handle_generate_image(db_session, job, context)
    await db_session.flush()

    versions = list(
        await db_session.scalars(select(ImageAsset).where(ImageAsset.scene_id == scene.id))
    )
    second = max(versions, key=lambda version: version.version)
    assert second.file_path is not None and not second.is_current
    assert second.status is ContentStatus.draft
    checks = list(
        await db_session.scalars(select(Job).where(Job.job_type == JobType.review_scene_image))
    )
    assert sorted(str(check.target_id) for check in checks) == sorted(
        [str(asset.id), str(second.id)]
    )
    assert all(check.estimated_cost_usd == image_review_estimate(PRICED) for check in checks)


async def test_with_quality_mode_off_one_image_is_drawn(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, scene, image = await _episode_image(
        db_session, storage, quality_mode=QualityMode.off, image_candidates=2
    )
    image.status = ContentStatus.approved
    await db_session.flush()

    job = await storyboard_service.queue_image_regeneration(
        db_session, episode, scene, estimator=PRICED
    )

    assert "candidates" not in job.payload
    count = await db_session.scalar(select(func.count()).select_from(Job))
    assert count == 1
