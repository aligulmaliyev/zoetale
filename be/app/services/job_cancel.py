"""M36: cancel a job (`POST /jobs/{id}/cancel`).

A queued job fails at once with "Cancelled", its target asset with it, and its budget
reservation is released (a failed job reserves nothing). A clip or sound job waiting on a
RunPod operation is not failed in the request (no provider is called there): it is marked
`cancel_requested` and made ready at once; its handler fails it on the next claim, and the
runner then cancels the operation through RunPod's `/cancel` and records the GPU time it
used, as for any clip given up. A job a handler is executing is 409 `job_running`.
"""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobStatus, JobType, VideoOperationStatus
from app.db.models.ambience_operation import AmbienceOperation
from app.db.models.job import Job
from app.db.models.video_operation import VideoOperation
from app.errors import InvalidTransitionError, JobFailed, JobRunningError
from app.services.job_service import fail_job, get_visible_job

logger = logging.getLogger(__name__)

CANCELLED = "Cancelled"
CANCEL_REQUESTED = "cancel_requested"
# Postgres: lock_not_available (`FOR UPDATE NOWAIT` on a row another transaction holds).
_LOCK_NOT_AVAILABLE = "55P03"
_LIVE = (VideoOperationStatus.starting, VideoOperationStatus.running)


def check_not_cancelled(job: Job) -> None:
    """Called first by the clip and sound handlers: a job the user cancelled fails (the
    runner then cancels its RunPod operation and records what it used)."""
    if job.payload.get(CANCEL_REQUESTED):
        raise JobFailed(CANCELLED)


async def _lock(session: AsyncSession, job_id: uuid.UUID) -> Job:
    try:
        job = await session.scalar(
            select(Job)
            .where(Job.id == job_id)
            .with_for_update(nowait=True)
            .execution_options(populate_existing=True)
        )
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) != _LOCK_NOT_AVAILABLE:
            raise
        await session.rollback()
        raise JobRunningError(
            "The job is being picked up right now; try again in a moment.",
            details={"job_id": str(job_id)},
        ) from error
    if job is None:  # deleted meanwhile
        raise InvalidTransitionError("The job is gone.", details={"job_id": str(job_id)})
    return job


async def _has_live_operation(session: AsyncSession, job: Job) -> bool:
    if job.job_type is JobType.generate_clip and job.target_id is not None:
        model: type[VideoOperation] | type[AmbienceOperation] = VideoOperation
        where = VideoOperation.clip_asset_id == job.target_id
    elif job.job_type is JobType.generate_ambience:
        model = AmbienceOperation
        where = AmbienceOperation.job_id == job.id
    else:
        return False
    found = await session.scalar(select(model.id).where(where, model.status.in_(_LIVE)).limit(1))
    return found is not None


async def cancel_job(session: AsyncSession, job_id: uuid.UUID) -> Job:
    """Cancel the user's job (404 for another user's); commits. 409 `job_running` while a
    handler executes it, and for a job that already ended."""
    await get_visible_job(session, job_id)
    return await cancel_queued_job(session, job_id)


async def cancel_queued_job(
    session: AsyncSession,
    job_id: uuid.UUID,
    *,
    before_commit: Callable[[Job], None] | None = None,
) -> Job:
    """Cancel a job whoever owns it (M38: the admin panel; the caller checked who may);
    commits, after `before_commit` (the admin audit entry) so both land together. The same
    409s as `cancel_job`."""
    job = await _lock(session, job_id)
    if job.status is JobStatus.running:
        raise JobRunningError(
            "It is running and cannot be stopped; wait for it to finish.",
            details={"job_id": str(job.id)},
        )
    if job.status is not JobStatus.queued:
        raise InvalidTransitionError("The job has already ended.", details={"job_id": str(job.id)})
    if await _has_live_operation(session, job):
        job.payload = {**job.payload, CANCEL_REQUESTED: True}
        # Ready at once (the database's clock, as the claim compares it).
        now = await session.scalar(select(func.now()))
        if now is not None:
            job.run_after = now
        logger.info("Cancel requested for job %s (%s)", job.id, job.job_type)
    else:
        await fail_job(session, job, CANCELLED)
        logger.info("Job %s (%s) cancelled", job.id, job.job_type)
    if before_commit is not None:
        before_commit(job)
    await session.commit()
    return job
