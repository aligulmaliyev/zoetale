"""M36: `POST /jobs/{id}/cancel`. A queued job fails with "Cancelled", its asset with it, and
its reservation is released; a clip waiting on RunPod is cancelled there once (GPU time
recorded) and never started again; a running job is 409."""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus
from app.errors import InvalidTransitionError, JobFailed, JobRunningError, JobWait
from app.services.job_cancel import CANCEL_REQUESTED, CANCELLED, cancel_job, check_not_cancelled
from app.services.job_service import claim_next_job, fail_job
from app.services.spending import reserved_by_series
from app.storage.local import LocalStorage
from app.workers.video_handler import cancel_abandoned_operations
from tests.fakes.runpod_http import job_status, run_accepted
from tests.integration.test_runpod_clips import (
    OS,
    PRICING,
    RunPod,
    budgeted_episode,
    clip_of,
    costs,
    narration,
    operations,
    queue,
    run,
)


async def test_a_queued_job_fails_with_its_clip_and_releases_its_reservation(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()
    episode = await budgeted_episode(db_session, storage, "1.00")
    job = await queue(db_session, episode, runpod)
    assert episode.series_id is not None
    assert await reserved_by_series(db_session, episode.series_id) > 0

    cancelled = await cancel_job(db_session, job.id)

    assert cancelled.status is JobStatus.failed
    assert cancelled.error_message == CANCELLED
    clip = await clip_of(db_session, job)
    assert (clip.status, clip.error_message) == (ContentStatus.failed, CANCELLED)
    assert await reserved_by_series(db_session, episode.series_id) == 0
    assert runpod.runs == 0


async def test_a_clip_waiting_on_runpod_is_cancelled_there_once_and_never_started_again(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)

    # The request calls no provider: it marks the job, still queued.
    cancelled = await cancel_job(db_session, job.id)
    assert cancelled.status is JobStatus.queued
    assert cancelled.payload[CANCEL_REQUESTED] is True

    # The runner: the handler refuses to go on, the job fails for good, and its running
    # operation is cancelled with what it used recorded.
    claimed = await claim_next_job(db_session)
    assert claimed is not None and claimed.id == job.id
    with pytest.raises(JobFailed) as failed:
        check_not_cancelled(claimed)
    await fail_job(db_session, claimed, failed.value)
    await db_session.commit()
    runpod.http.add(
        httpx.Response(200, json={"id": "rp-1", "status": "CANCELLED"}),
        job_status("CANCELLED", job_id="rp-1", delay_ms=500, execution_ms=2500),
    )
    assert job.target_id is not None
    cancelled_operations = await cancel_abandoned_operations(
        db_session,
        job.target_id,
        video_providers=runpod.providers,
        pricing=PRICING,
        reason="The clip's job failed, so its generation was cancelled.",
    )

    assert cancelled_operations == 1
    assert runpod.runs == 1
    assert len(runpod.http.paths("/cancel/rp-1")) == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    (cost,) = await costs(db_session)
    assert cost.cost_usd == PRICING.compute_cost(3000)
    clip = await clip_of(db_session, job)
    assert (clip.status, clip.error_message) == (ContentStatus.failed, CANCELLED)


async def test_a_running_job_cannot_be_cancelled(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()
    job = await queue(db_session, await narration(db_session, storage), runpod)
    claimed = await claim_next_job(db_session)
    assert claimed is not None and claimed.id == job.id

    with pytest.raises(JobRunningError):
        await cancel_job(db_session, job.id)


async def test_an_ended_job_cannot_be_cancelled(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()
    job = await queue(db_session, await narration(db_session, storage), runpod)
    await cancel_job(db_session, job.id)

    with pytest.raises(InvalidTransitionError):
        await cancel_job(db_session, job.id)
