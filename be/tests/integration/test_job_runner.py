"""The job runner against real, committed transactions (several connections at once)."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    ContentStatus,
    CostKind,
    JobStatus,
    JobType,
    ProjectStage,
    TtsProviderName,
)
from app.db.models.asset import ImageAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.errors import (
    InvalidTransitionError,
    JobFailed,
    JobWait,
    ProviderTransientError,
    ProviderValidationError,
)
from app.media.ffmpeg import exit_error
from app.providers.base import AspectRatio, GeneratedImage
from app.providers.usage import Usage, report_usage
from app.services import (
    character_drafting,
    job_service,
    script_service,
    storyboard_service,
    voiceover_service,
)
from app.services.asset_versions import list_versions
from app.services.project_loading import get_project
from app.storage.local import LocalStorage, image_path
from app.workers.handlers import JobContext, handle_generate_image
from app.workers.runner import JobRunner, retry_delay_seconds
from tests.factories import add_image, add_scene, make_project, make_series
from tests.fakes.providers import (
    GEMINI_UNAVAILABLE_REASON,
    FakeImageProvider,
    FakeTextProvider,
    FakeTtsProvider,
    ToneTtsProvider,
    fake_tts_providers,
    tiny_png,
)

Sessionmaker = async_sessionmaker[AsyncSession]


@dataclass
class FailingImageProvider:
    error: Exception
    calls: int = 0

    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        self.calls += 1
        raise self.error


@dataclass
class SlowImageProvider(FakeImageProvider):
    delay_seconds: float = 0.05
    scene_numbers: list[int] = field(default_factory=list)

    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        assert scene_number is not None
        self.scene_numbers.append(scene_number)
        await asyncio.sleep(self.delay_seconds)
        return await super().generate_image(
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            reference_image=reference_image,
            scene_number=scene_number,
            character_references=character_references,
            style_references=style_references,
        )


def _runner(
    sessionmaker: Sessionmaker,
    context: JobContext,
    *,
    max_attempts: int = 3,
    concurrency: int = 2,
    retry_base_delay_seconds: float = 0,
) -> JobRunner:
    return JobRunner(
        sessionmaker,
        context,
        concurrency=concurrency,
        poll_interval_seconds=0.01,
        max_attempts=max_attempts,
        retry_base_delay_seconds=retry_base_delay_seconds,
    )


async def _create_storyboard_project(
    sessionmaker: Sessionmaker, scene_count: int = 2, *, is_scene_1_approved: bool = False
) -> uuid.UUID:
    project = make_project(ProjectStage.storyboard)
    for _ in range(scene_count):
        add_scene(project)
    async with sessionmaker() as session:
        session.add(project)
        await session.commit()
    if is_scene_1_approved:
        await _give_scene_1_an_approved_image(sessionmaker, project.id)
    return project.id


async def _give_scene_1_an_approved_image(
    sessionmaker: Sessionmaker, project_id: uuid.UUID
) -> None:
    async with sessionmaker() as session:
        project = await get_project(session, project_id)
        scene = project.scenes[0]
        image = add_image(scene, ContentStatus.approved)
        image.file_path = image_path(project.id, scene.id, 1, "image/png")
        await session.commit()


async def _queue_images(
    sessionmaker: Sessionmaker, project_id: uuid.UUID, *, skip_reference: bool = False
) -> list[uuid.UUID]:
    async with sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        queued = await storyboard_service.queue_images(
            session, project, skip_reference=skip_reference
        )
        return [job.id for job in queued.jobs]


async def _queue_regeneration(
    sessionmaker: Sessionmaker, project_id: uuid.UUID, scene_index: int
) -> uuid.UUID:
    async with sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        job = await storyboard_service.queue_image_regeneration(
            session, project, project.scenes[scene_index]
        )
        return job.id


async def _job(sessionmaker: Sessionmaker, job_id: uuid.UUID) -> Job:
    async with sessionmaker() as session:
        return await job_service.get_job(session, job_id)


async def _image(sessionmaker: Sessionmaker, asset_id: uuid.UUID | None) -> ImageAsset:
    assert asset_id is not None
    async with sessionmaker() as session:
        image = await session.get(ImageAsset, asset_id)
        assert image is not None
        return image


async def _wait_until_succeeded(
    sessionmaker: Sessionmaker, job_ids: list[uuid.UUID], *, timeout_seconds: float = 20
) -> list[Job]:
    """Poll until every job succeeded (a background runner is doing the work)."""
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while True:
        jobs = [await _job(sessionmaker, job_id) for job_id in job_ids]
        if all(job.status is JobStatus.succeeded for job in jobs):
            return jobs
        assert asyncio.get_running_loop().time() < deadline, [job.status for job in jobs]
        await asyncio.sleep(0.02)


async def _set_job(sessionmaker: Sessionmaker, job_id: uuid.UUID, **values: object) -> None:
    """Arrange a job's state directly (tests only)."""
    async with sessionmaker() as session:
        job = await job_service.get_job(session, job_id)
        for name, value in values.items():
            setattr(job, name, value)
        await session.commit()


# --- Claiming -----------------------------------------------------------------------------


async def test_claim_takes_the_oldest_ready_job_and_marks_it_running(
    committed_sessionmaker: Sessionmaker,
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        not_ready = job_service.create_job(session, project, JobType.generate_script)
        not_ready.run_after = datetime.now(UTC) + timedelta(hours=1)
        await session.commit()
        oldest = job_service.create_job(session, project, JobType.generate_script)
        await session.commit()
        newest = job_service.create_job(session, project, JobType.generate_script)
        await session.commit()

    async with committed_sessionmaker() as session:
        claimed = await job_service.claim_next_job(session)

    assert claimed is not None and claimed.id == oldest.id
    job = await _job(committed_sessionmaker, oldest.id)
    assert job.status is JobStatus.running
    assert job.attempts == 1
    assert job.started_at is not None
    assert (await _job(committed_sessionmaker, newest.id)).status is JobStatus.queued
    assert (await _job(committed_sessionmaker, not_ready.id)).status is JobStatus.queued


async def test_claim_skips_jobs_locked_by_another_worker(
    committed_sessionmaker: Sessionmaker,
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    first_id, second_id = await _queue_images(
        committed_sessionmaker, project_id, skip_reference=True
    )

    async with committed_sessionmaker() as worker_a, committed_sessionmaker() as worker_b:
        # Worker A holds the row lock on the first job, mid-claim.
        locked = await worker_a.scalar(select(Job).where(Job.id == first_id).with_for_update())
        assert locked is not None
        claimed_by_b = await job_service.claim_next_job(worker_b)
        await worker_a.rollback()

    assert claimed_by_b is not None and claimed_by_b.id == second_id


async def test_empty_queue_claims_nothing(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    assert await _runner(committed_sessionmaker, job_context).run_next() is None


# --- Running handlers ---------------------------------------------------------------------


async def test_image_job_produces_a_pending_image(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)

    assert await _runner(committed_sessionmaker, job_context).run_next() == job_id

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.succeeded
    assert job.finished_at is not None and job.error_message is None
    image = await _image(committed_sessionmaker, job.target_id)
    assert image.status is ContentStatus.pending_approval
    assert image.file_path is not None
    assert storage.resolve(image.file_path).read_bytes() == tiny_png()
    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert provider.calls[0]["has_reference"] is False
    assert provider.calls[0]["scene_number"] == 1


async def test_image_job_gets_scene_1_as_reference_once_approved(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, job_context)
    await runner.run_next()
    async with committed_sessionmaker() as session:
        await storyboard_service.approve_scene_image(
            session, (await get_project(session, project_id)).scenes[0].id
        )

    await _queue_images(committed_sessionmaker, project_id)
    await runner.run_next()

    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert [call["has_reference"] for call in provider.calls] == [False, True]
    assert [call["scene_number"] for call in provider.calls] == [1, 2]


async def test_an_image_edit_sends_the_version_it_changes(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, job_context)
    await runner.run_next()
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        scene = project.scenes[0]
        edited_id = scene.current_image.id  # type: ignore[union-attr]
        job = await storyboard_service.queue_image_regeneration(
            session, project, scene, instruction="make the sky stormy"
        )
        job_id = job.id

    assert await runner.run_next() == job_id

    finished = await _job(committed_sessionmaker, job_id)
    assert finished.status is JobStatus.succeeded
    edit = await _image(committed_sessionmaker, finished.target_id)
    assert edit.version == 2
    assert edit.status is ContentStatus.pending_approval
    assert edit.reference_snapshot == [{"type": "image", "id": str(edited_id)}]
    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert provider.calls[-1]["has_reference"] is True
    assert "make the sky stormy" in str(provider.calls[-1]["prompt"])
    assert "Keep everything else" in str(provider.calls[-1]["prompt"])


async def test_editing_a_scene_without_a_finished_image_is_409(
    committed_sessionmaker: Sessionmaker,
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        with pytest.raises(InvalidTransitionError):
            await storyboard_service.queue_image_regeneration(
                session, project, project.scenes[0], instruction="brighter"
            )


async def test_reference_is_decided_when_the_job_starts(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    # Scene 2 is queued while scene 1 has no approved image ...
    job_id = await _queue_regeneration(committed_sessionmaker, project_id, scene_index=1)
    # ... and scene 1 is approved before the job starts: the job uses it.
    await _give_scene_1_an_approved_image(committed_sessionmaker, project_id)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        scene_1_image = project.scenes[0].current_image
        assert scene_1_image is not None and scene_1_image.file_path is not None
        await storage.write_bytes(scene_1_image.file_path, tiny_png())

    assert await _runner(committed_sessionmaker, job_context).run_next() == job_id

    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert provider.calls[0]["has_reference"] is True


async def test_scene_1_is_the_scene_at_position_0_when_the_job_starts(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker, is_scene_1_approved=True)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        scene_1_image = project.scenes[0].current_image
        assert scene_1_image is not None and scene_1_image.file_path is not None
        await storage.write_bytes(scene_1_image.file_path, tiny_png())
    job_id = await _queue_regeneration(committed_sessionmaker, project_id, scene_index=1)
    # Move the queued scene to position 0: it is now scene 1 and gets no reference.
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        second, first = project.scenes[1], project.scenes[0]
        first.position, second.position = 1, 0
        await session.commit()

    assert await _runner(committed_sessionmaker, job_context).run_next() == job_id

    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert provider.calls[0]["has_reference"] is False
    assert provider.calls[0]["scene_number"] == 1


async def test_script_job_creates_scenes(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    async with committed_sessionmaker() as session:
        project = make_project()
        session.add(project)
        await session.commit()
        job = await script_service.queue_script_generation(session, project)

    await _runner(committed_sessionmaker, job_context).run_next()

    assert (await _job(committed_sessionmaker, job.id)).status is JobStatus.succeeded
    async with committed_sessionmaker() as session:
        project = await get_project(session, project.id)
        assert len(project.scenes) == 6
        assert {scene.script_status for scene in project.scenes} == {ContentStatus.pending_approval}
    text_provider = job_context.text_provider
    assert isinstance(text_provider, FakeTextProvider)
    assert text_provider.calls[0]["scene_count"] == 6


async def test_script_job_replaces_unapproved_scenes(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    async with committed_sessionmaker() as session:
        project = make_project()
        for _ in range(3):
            add_scene(project, ContentStatus.pending_approval)
        session.add(project)
        await session.commit()
        old_ids = {scene.id for scene in project.scenes}
        await script_service.queue_script_generation(session, project)

    await _runner(committed_sessionmaker, job_context).run_next()

    async with committed_sessionmaker() as session:
        project = await get_project(session, project.id)
        assert len(project.scenes) == 6
        assert not old_ids & {scene.id for scene in project.scenes}
        assert [scene.position for scene in project.scenes] == [0, 1, 2, 3, 4, 5]


async def test_audio_job_produces_pending_audio_with_duration(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project = make_project(ProjectStage.voiceover)
    add_scene(project)
    async with committed_sessionmaker() as session:
        session.add(project)
        await session.commit()

    async with committed_sessionmaker() as session:
        locked = await get_project(session, project.id, for_update=True)
        (job,) = await voiceover_service.queue_audio(
            session, locked, tts_providers=job_context.tts_providers
        )

    await _runner(committed_sessionmaker, job_context).run_next()

    async with committed_sessionmaker() as session:
        loaded = await get_project(session, project.id)
        audio = loaded.scenes[0].current_audio
        assert audio is not None and audio.status is ContentStatus.pending_approval
        assert audio.duration_ms is not None and 700 <= audio.duration_ms <= 1000
        assert audio.file_path is not None and audio.subtitle_path is not None
        assert storage.resolve(audio.subtitle_path).read_text().startswith("1\n")
    assert (await _job(committed_sessionmaker, job.id)).status is JobStatus.succeeded


async def _queue_gemini_audio(committed_sessionmaker: Sessionmaker) -> tuple[uuid.UUID, Job]:
    """A voiceover project voiced by Gemini (`Kore`, calm style) with one queued audio job."""
    project = make_project(ProjectStage.voiceover)
    project.tts_provider = TtsProviderName.gemini
    project.voice_name = "Kore"
    project.narration_style = "calm documentary narrator"
    add_scene(project)
    async with committed_sessionmaker() as session:
        session.add(project)
        await session.commit()
    async with committed_sessionmaker() as session:
        locked = await get_project(session, project.id, for_update=True)
        (job,) = await voiceover_service.queue_audio(
            session, locked, tts_providers=fake_tts_providers(FakeTtsProvider())
        )
    return project.id, job


async def test_audio_job_uses_the_project_provider_voice_and_style(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    gemini = ToneTtsProvider()
    context = replace(job_context, tts_providers=fake_tts_providers(gemini))
    project_id, job = await _queue_gemini_audio(committed_sessionmaker)

    await _runner(committed_sessionmaker, context).run_next()

    assert (await _job(committed_sessionmaker, job.id)).status is JobStatus.succeeded
    assert [(call["voice"], call["style"]) for call in gemini.calls] == [
        ("Kore", "calm documentary narrator")
    ]
    async with committed_sessionmaker() as session:
        audio = (await get_project(session, project_id)).scenes[0].current_audio
        assert audio is not None and audio.status is ContentStatus.pending_approval


async def test_audio_job_whose_provider_became_unavailable_fails_without_retry(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    project_id, job = await _queue_gemini_audio(committed_sessionmaker)
    context = replace(
        job_context,
        tts_providers=fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON),
    )

    await _runner(committed_sessionmaker, context, max_attempts=3).run_next()

    failed = await _job(committed_sessionmaker, job.id)
    assert failed.status is JobStatus.failed
    assert failed.attempts == 1
    assert failed.error_message is not None and "GEMINI_API_KEY" in failed.error_message
    async with committed_sessionmaker() as session:
        audio = (await get_project(session, project_id)).scenes[0].current_audio
        assert audio is not None and audio.status is ContentStatus.failed


# --- Retry policy -------------------------------------------------------------------------


async def test_provider_error_fails_the_job_and_asset_without_retry(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    provider = FailingImageProvider(ProviderTransientError("Gemini is overloaded"))
    context = replace(job_context, image_provider=provider)
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, context, max_attempts=3)

    await runner.run_next()

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.failed
    assert job.attempts == 1
    assert job.error_message == "Gemini is overloaded"
    image = await _image(committed_sessionmaker, job.target_id)
    assert image.status is ContentStatus.failed
    assert image.error_message == "Gemini is overloaded"
    assert await runner.run_next() is None
    assert provider.calls == 1


async def test_a_job_failed_error_fails_at_once_without_retry(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    provider = FailingImageProvider(JobFailed("Nothing to do here"))
    context = replace(job_context, image_provider=provider)
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, context, max_attempts=3)

    await runner.run_next()

    job = await _job(committed_sessionmaker, job_id)
    assert (job.status, job.attempts, job.error_message) == (
        JobStatus.failed,
        1,
        "Nothing to do here",
    )
    assert await runner.run_next() is None
    assert provider.calls == 1


async def test_an_ffmpeg_error_fails_at_once_with_its_reason_and_logs_the_stderr(
    committed_sessionmaker: Sessionmaker,
    job_context: JobContext,
    caplog: pytest.LogCaptureFixture,
) -> None:
    stderr = (
        "[Parsed_aresample_1 @ 0x5ae08ee0cc80] Cannot select channel layout for the link\n"
        "Error while filtering: Invalid argument"
    )
    provider = FailingImageProvider(exit_error("ffmpeg", 1, stderr))
    context = replace(job_context, image_provider=provider)
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, context, max_attempts=3)

    with caplog.at_level(logging.WARNING, logger="app.workers.runner"):
        await runner.run_next()

    reason = "ffmpeg exited with code 1: Cannot select channel layout for the link"
    job = await _job(committed_sessionmaker, job_id)
    assert (job.status, job.attempts, job.error_message) == (JobStatus.failed, 1, reason)
    image = await _image(committed_sessionmaker, job.target_id)
    assert (image.status, image.error_message) == (ContentStatus.failed, reason)
    assert "Error while filtering: Invalid argument" in caplog.text
    assert await runner.run_next() is None
    assert provider.calls == 1


async def test_unexpected_error_is_retried_then_fails_after_max_attempts(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    provider = FailingImageProvider(RuntimeError("bug"))
    context = replace(job_context, image_provider=provider)
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, context, max_attempts=2)

    await runner.run_next()

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.queued
    assert job.attempts == 1
    assert job.error_message == "bug"
    assert (await _image(committed_sessionmaker, job.target_id)).status is ContentStatus.generating

    assert await runner.run_next() == job_id

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.failed
    assert job.attempts == 2
    assert (await _image(committed_sessionmaker, job.target_id)).status is ContentStatus.failed
    assert provider.calls == 2


async def test_retry_waits_for_the_backoff(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    context = replace(job_context, image_provider=FailingImageProvider(RuntimeError("bug")))
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    runner = _runner(committed_sessionmaker, context, retry_base_delay_seconds=30)

    await runner.run_next()

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.queued
    assert job.run_after > datetime.now(UTC) + timedelta(seconds=20)
    assert await runner.run_next() is None


@pytest.mark.parametrize(
    ("attempts", "expected_seconds"), [(1, 2.0), (2, 4.0), (3, 8.0), (10, 60.0)]
)
def test_retry_delay_grows_exponentially(attempts: int, expected_seconds: float) -> None:
    assert retry_delay_seconds(attempts) == expected_seconds


# --- Crash recovery -----------------------------------------------------------------------


async def test_recovery_requeues_interrupted_jobs(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    async with committed_sessionmaker() as session:
        await job_service.claim_next_job(session)  # the worker then "crashes"

    recovered = await _runner(committed_sessionmaker, job_context, max_attempts=3).recover()

    assert [job.id for job in recovered] == [job_id]
    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.queued
    assert job.attempts == 1
    assert (await _image(committed_sessionmaker, job.target_id)).status is ContentStatus.generating
    # The recovered job runs normally.
    assert await _runner(committed_sessionmaker, job_context).run_next() == job_id
    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.succeeded and job.attempts == 2


async def test_recovery_fails_jobs_that_used_every_attempt(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    async with committed_sessionmaker() as session:
        await job_service.claim_next_job(session)
    await _set_job(committed_sessionmaker, job_id, attempts=3)

    await _runner(committed_sessionmaker, job_context, max_attempts=3).recover()

    job = await _job(committed_sessionmaker, job_id)
    assert job.status is JobStatus.failed
    assert job.error_message is not None and "interrupted" in job.error_message
    assert (await _image(committed_sessionmaker, job.target_id)).status is ContentStatus.failed


# --- Concurrency and idempotency ----------------------------------------------------------


async def test_two_runners_never_process_the_same_job(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    provider = SlowImageProvider()
    context = replace(job_context, image_provider=provider)
    project_id = await _create_storyboard_project(committed_sessionmaker, scene_count=8)
    job_ids = await _queue_images(committed_sessionmaker, project_id, skip_reference=True)
    runners = [_runner(committed_sessionmaker, context, concurrency=3) for _ in range(2)]

    for runner in runners:
        await runner.start()
    try:
        jobs = await _wait_until_succeeded(committed_sessionmaker, job_ids)
    finally:
        for runner in runners:
            await runner.stop()

    assert sorted(provider.scene_numbers) == list(range(1, 9))  # one call per job
    assert all(job.attempts == 1 for job in jobs)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        for scene in project.scenes:
            assert len(await list_versions(session, ImageAsset, scene.id)) == 1


async def test_running_a_finished_job_again_does_nothing(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    await _runner(committed_sessionmaker, job_context).run_next()

    async with committed_sessionmaker() as session:
        job = await job_service.get_job(session, job_id)
        await handle_generate_image(session, job, job_context)
        await session.commit()

    provider = job_context.image_provider
    assert isinstance(provider, FakeImageProvider)
    assert len(provider.calls) == 1
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        images = await list_versions(session, ImageAsset, project.scenes[0].id)
        assert [(image.version, image.status) for image in images] == [
            (1, ContentStatus.pending_approval)
        ]


async def test_rerun_after_crash_replaces_the_orphan_file_of_its_own_version(
    committed_sessionmaker: Sessionmaker, job_context: JobContext, storage: LocalStorage
) -> None:
    project_id = await _create_storyboard_project(committed_sessionmaker)
    (job_id,) = await _queue_images(committed_sessionmaker, project_id)
    async with committed_sessionmaker() as session:
        project = await get_project(session, project_id)
        scene = project.scenes[0]
    # A crashed attempt wrote the file but never committed `file_path`.
    orphan = image_path(project_id, scene.id, 1, "image/png")
    other_version = image_path(project_id, scene.id, 2, "image/png")
    await storage.write_bytes(orphan, b"half-finished")
    await storage.write_bytes(other_version, b"keep me")

    await _runner(committed_sessionmaker, job_context).run_next()

    assert (await _job(committed_sessionmaker, job_id)).status is JobStatus.succeeded
    assert storage.resolve(orphan).read_bytes() == tiny_png()
    assert storage.resolve(other_version).read_bytes() == b"keep me"


# --- Lifespan -----------------------------------------------------------------------------


async def test_app_lifespan_starts_and_stops_the_runner(
    committed_sessionmaker: Sessionmaker,
    job_context: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(main, "get_sessionmaker", lambda: committed_sessionmaker)
    monkeypatch.setattr(
        JobContext, "from_settings", classmethod(lambda _cls, _s, **_options: job_context)
    )
    async with committed_sessionmaker() as session:
        project = make_project()
        session.add(project)
        await session.commit()
        job = await script_service.queue_script_generation(session, project)

    app = main.create_app()
    async with app.router.lifespan_context(app):
        assert isinstance(app.state.job_runner, JobRunner)
        await _wait_until_succeeded(committed_sessionmaker, [job.id])


async def test_a_draft_job_keeps_its_result_after_the_runner_commits(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    series = make_series()
    async with committed_sessionmaker() as session:
        session.add(series)
        await session.commit()
    async with committed_sessionmaker() as session:
        job = await character_drafting.queue_draft(session, series.id, phrase="quzu")

    await _runner(committed_sessionmaker, job_context).run_next()

    finished = await _job(committed_sessionmaker, job.id)
    assert finished.status is JobStatus.succeeded
    assert finished.result is not None and finished.result["name"] == "Quzu"


async def _queued_series_job(sessionmaker: Sessionmaker) -> Job:
    series = make_series()
    async with sessionmaker() as session:
        session.add(series)
        await session.commit()
        job = job_service.create_job(session, series, JobType.draft_character, payload={})
        await session.commit()
        return job


async def test_a_waiting_job_goes_back_to_the_queue_without_using_an_attempt(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    job = await _queued_series_job(committed_sessionmaker)

    async def wait(_session: AsyncSession, _job: Job, _context: JobContext) -> None:
        raise JobWait(30, "operation pending")

    runner = JobRunner(
        committed_sessionmaker,
        job_context,
        concurrency=1,
        poll_interval_seconds=0.01,
        max_attempts=1,
        handlers={JobType.draft_character: wait},
    )
    await runner.run_next()
    after_one = await _job(committed_sessionmaker, job.id)

    assert (after_one.status, after_one.attempts, after_one.wait_count) == (JobStatus.queued, 0, 1)
    assert after_one.run_after > datetime.now(UTC) + timedelta(seconds=20)
    assert await runner.run_next() is None  # not claimable before run_after


async def test_billed_calls_are_recorded_even_when_the_job_fails(
    committed_sessionmaker: Sessionmaker, job_context: JobContext
) -> None:
    job = await _queued_series_job(committed_sessionmaker)

    async def billed_then_failed(_session: AsyncSession, _job: Job, _context: JobContext) -> None:
        report_usage(
            Usage(
                kind=CostKind.text,
                provider="gemini",
                model="gemini-3.8-flash",
                units={"input_tokens": 1_000_000, "output_tokens": 0},
            )
        )
        raise ProviderValidationError("The answer did not match the schema.")

    runner = JobRunner(
        committed_sessionmaker,
        job_context,
        concurrency=1,
        poll_interval_seconds=0.01,
        max_attempts=3,
        handlers={JobType.draft_character: billed_then_failed},
    )
    await runner.run_next()

    assert (await _job(committed_sessionmaker, job.id)).status is JobStatus.failed
    async with committed_sessionmaker() as session:
        (cost,) = list(await session.scalars(select(GenerationCost)))
    assert (cost.job_id, cost.series_id, cost.cost_usd) == (job.id, job.series_id, Decimal("0.75"))
