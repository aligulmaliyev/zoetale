"""Render progress written by the render job, and reset when a job is claimed."""

import functools
import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import JobStatus, JobType, ProjectStage
from app.services import job_service, render_service
from app.services.progress import ProgressThrottle
from app.services.project_loading import get_project
from app.storage.local import LocalStorage
from app.workers import handlers
from app.workers.handlers import JobContext
from app.workers.runner import JobRunner
from scripts.run_pipeline import run_pipeline
from tests.factories import make_project
from tests.fakes.providers import (
    FakeImageProvider,
    FakeTextProvider,
    ToneTtsProvider,
    fake_tts_providers,
)

Sessionmaker = async_sessionmaker[AsyncSession]


async def _completed_project(sessionmaker: Sessionmaker, storage: LocalStorage) -> uuid.UUID:
    """A project rendered once through the real pipeline (fake providers, real ffmpeg)."""
    async with sessionmaker() as session:
        project = make_project()
        session.add(project)
        await session.commit()
        await run_pipeline(
            session,
            project,
            text_provider=FakeTextProvider(),
            image_provider=FakeImageProvider(),
            tts_providers=fake_tts_providers(ToneTtsProvider()),
            storage=storage,
            image_concurrency=2,
            max_scenes=3,
            report=lambda _message: None,
        )
        return project.id


async def _queue_render(sessionmaker: Sessionmaker, project_id: uuid.UUID) -> uuid.UUID:
    async with sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        job = await render_service.queue_render(session, project, burn_subtitles=True)
        return job.id


async def _progress(sessionmaker: Sessionmaker, job_id: uuid.UUID) -> int | None:
    async with sessionmaker() as session:
        return (await job_service.get_job(session, job_id)).progress_percent


async def test_render_job_writes_growing_progress_and_ends_at_100(
    committed_sessionmaker: Sessionmaker,
    job_context: JobContext,
    storage: LocalStorage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = await _completed_project(committed_sessionmaker, storage)
    job_id = await _queue_render(committed_sessionmaker, project_id)
    # No throttling interval, so a tiny render still reports several values.
    monkeypatch.setattr(
        handlers, "ProgressThrottle", functools.partial(ProgressThrottle, min_interval_seconds=0)
    )
    written: list[int] = []
    committed_before_each_write: list[int | None] = []
    set_job_progress = job_service.set_job_progress

    async def spy(session: AsyncSession, spied_job_id: uuid.UUID, percent: int) -> None:
        # Seen from another connection: every earlier write is already committed.
        committed_before_each_write.append(await _progress(committed_sessionmaker, job_id))
        written.append(percent)
        await set_job_progress(session, spied_job_id, percent)

    monkeypatch.setattr(job_service, "set_job_progress", spy)

    runner = JobRunner(
        committed_sessionmaker,
        job_context,
        concurrency=1,
        poll_interval_seconds=0.01,
        max_attempts=3,
    )
    assert await runner.run_next() == job_id

    async with committed_sessionmaker() as session:
        job = await job_service.get_job(session, job_id)
        assert job.status is JobStatus.succeeded
        assert job.progress_percent == 100
    assert len(written) >= 3
    assert written == sorted(set(written))
    assert all(0 <= percent < 100 for percent in written)
    assert committed_before_each_write == [None, *written[:-1]]


async def test_claim_clears_progress_from_a_previous_attempt(
    committed_sessionmaker: Sessionmaker,
) -> None:
    async with committed_sessionmaker() as session:
        project = make_project(ProjectStage.render)
        session.add(project)
        await session.commit()
        job = job_service.create_job(session, project, JobType.render_video)
        job.progress_percent = 73  # left over from a crashed attempt
        await session.commit()

    async with committed_sessionmaker() as session:
        claimed = await job_service.claim_next_job(session)

    assert claimed is not None and claimed.id == job.id
    assert await _progress(committed_sessionmaker, job.id) is None


async def test_progress_is_ignored_once_the_job_is_not_running(
    committed_sessionmaker: Sessionmaker,
) -> None:
    async with committed_sessionmaker() as session:
        project = make_project(ProjectStage.render)
        session.add(project)
        await session.commit()
        job = job_service.create_job(session, project, JobType.render_video)
        await session.commit()

    async with committed_sessionmaker() as session:
        await job_service.set_job_progress(session, job.id, 40)
        await session.commit()
    assert await _progress(committed_sessionmaker, job.id) is None  # still queued

    async with committed_sessionmaker() as session:
        await job_service.claim_next_job(session)
    async with committed_sessionmaker() as session:
        await job_service.set_job_progress(session, job.id, 40)
        await session.commit()
    assert await _progress(committed_sessionmaker, job.id) == 40
