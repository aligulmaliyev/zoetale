"""Background job loop (CLAUDE.md §9), started and stopped by the FastAPI lifespan.

Retry policy, one place per failure type:
- `ProviderError`: the provider already retried transient errors, so the job and its
  target asset fail at once. The runner never retries it.
- Any other exception, and a crash (job found `running` at startup): the job is queued
  again with exponential backoff until it has run `max_attempts` times, then it fails.
"""

import asyncio
import logging
import os
import socket
import time
import uuid
from contextlib import suppress

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import JobStatus, JobType
from app.db.models.job import Job
from app.db.models.platform import ProviderThrottle, WorkerHeartbeat
from app.errors import FfmpegError, JobFailed, JobWait, ProviderError
from app.logging_config import log_context
from app.providers.usage import Usage, collect_usage
from app.services import credits, email_service, platform_controls
from app.services.entitlements import DefaultLimits
from app.services.generation_access import job_engine, writes_files
from app.services.job_service import (
    claim_job,
    claim_next_job,
    fail_job,
    get_job,
    is_rate_limited,
    mark_job_succeeded,
    recover_interrupted_jobs,
    requeue_job,
    wait_for_job,
    wait_for_rate_limit,
)
from app.services.spending import record_usages
from app.services.storage_usage import mark_stale
from app.workers.ambience_handler import cancel_abandoned_sound
from app.workers.handlers import HANDLERS, JobContext, JobHandler, bind_owner_key
from app.workers.video_handler import cancel_abandoned_operations

logger = logging.getLogger(__name__)

RETRY_BASE_DELAY_SECONDS = 2.0
RETRY_MAX_DELAY_SECONDS = 60.0
SHUTDOWN_TIMEOUT_SECONDS = 10.0
# M43: how often the runner tells the admin panel it is alive.
HEARTBEAT_INTERVAL_SECONDS = 15.0


def retry_delay_seconds(
    attempts: int,
    *,
    base_delay_seconds: float = RETRY_BASE_DELAY_SECONDS,
    max_delay_seconds: float = RETRY_MAX_DELAY_SECONDS,
) -> float:
    """Exponential backoff after the `attempts`-th failed run: base, 2*base, 4*base, ..."""
    return min(base_delay_seconds * 2.0 ** max(attempts - 1, 0), max_delay_seconds)


class JobRunner:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        context: JobContext,
        *,
        concurrency: int,
        poll_interval_seconds: float,
        max_attempts: int,
        handlers: dict[JobType, JobHandler] | None = None,
        retry_base_delay_seconds: float = RETRY_BASE_DELAY_SECONDS,
        shutdown_timeout_seconds: float = SHUTDOWN_TIMEOUT_SECONDS,
        user_job_concurrency: int = DefaultLimits.job_concurrency,
        provider_caps: dict[str, int] | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._provider_caps = provider_caps or {}
        self._user_job_concurrency = user_job_concurrency
        self._context = context
        self._concurrency = concurrency
        self._poll_interval_seconds = poll_interval_seconds
        self._max_attempts = max_attempts
        self._handlers = handlers if handlers is not None else HANDLERS
        self._retry_base_delay_seconds = retry_base_delay_seconds
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        self._wakeup = asyncio.Event()
        self._is_stopping = False
        self._loop_task: asyncio.Task[None] | None = None
        self._worker_id = f"{socket.gethostname()}:{os.getpid()}"
        self._last_heartbeat = 0.0

    async def start(self) -> None:
        """Recover interrupted jobs, then start polling in the background."""
        await self.recover()
        self._is_stopping = False
        self._loop_task = asyncio.create_task(self._run_loop(), name="job-runner")

    async def stop(self) -> None:
        """Stop claiming, let running jobs finish briefly, then cancel the rest.

        A cancelled job stays `running` and is recovered on the next start.
        """
        self._is_stopping = True
        self._wakeup.set()
        if self._loop_task is not None:
            await self._loop_task
            self._loop_task = None
        if not self._tasks:
            return
        _, pending = await asyncio.wait(self._tasks, timeout=self._shutdown_timeout_seconds)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def recover(self) -> list[Job]:
        async with self._sessionmaker() as session:
            jobs = await recover_interrupted_jobs(session, max_attempts=self._max_attempts)
            failed = [
                (job.id, job.job_type, job.target_id)
                for job in jobs
                if job.status is JobStatus.failed
            ]
        if jobs:
            logger.warning("Recovered %d interrupted job(s)", len(jobs))
        for job_id, job_type, target_id in failed:
            await self._cancel_operations(job_id, job_type, target_id)
        return jobs

    async def run_next(self) -> uuid.UUID | None:
        """Claim one job and run it to the end; returns its id, or None if none was ready."""
        job_id = await self._claim()
        if job_id is not None:
            await self._execute(job_id)
        return job_id

    async def run_job(self, job_id: uuid.UUID) -> bool:
        """Claim one given job if it is still queued and run it to the end; False when it
        was not queued any more (another runner took it, or it ended)."""
        async with self._sessionmaker() as session:
            job = await claim_job(session, job_id)
        if job is None:
            return False
        await self._execute(job_id)
        return True

    async def _claim(self) -> uuid.UUID | None:
        async with self._sessionmaker() as session:
            # M43: nothing starts during maintenance, and no job of an engine an admin
            # turned off (they wait in the queue).
            controls = await platform_controls.controls(session)
            if controls.maintenance.is_on:
                await session.rollback()
                return None
            job = await claim_next_job(
                session,
                default_job_concurrency=self._user_job_concurrency,
                provider_caps=self._provider_caps,
                paused_groups=[engine.value for engine in controls.disabled_engines],
            )
            return job.id if job is not None else None

    async def heartbeat(self) -> None:
        """M43: upsert this runner's row (the admin panel's health page)."""
        async with self._sessionmaker() as session:
            statement = insert(WorkerHeartbeat).values(
                worker_id=self._worker_id,
                hostname=socket.gethostname(),
                running_jobs=len(self._tasks),
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.worker_id],
                    set_={"running_jobs": len(self._tasks), "updated_at": func.now()},
                )
            )
            await session.commit()

    async def _heartbeat_if_due(self) -> None:
        now = time.monotonic()
        if now - self._last_heartbeat < HEARTBEAT_INTERVAL_SECONDS:
            return
        self._last_heartbeat = now
        try:
            await self.heartbeat()
        except Exception:
            logger.exception("Could not record the runner's heartbeat")

    async def _run_loop(self) -> None:
        while not self._is_stopping:
            self._wakeup.clear()
            await self._heartbeat_if_due()
            try:
                while len(self._tasks) < self._concurrency and not self._is_stopping:
                    job_id = await self._claim()
                    if job_id is None:
                        break
                    task = asyncio.create_task(self._execute(job_id), name=f"job-{job_id}")
                    self._tasks.add(task)
                    task.add_done_callback(self._on_task_done)
            except Exception:
                logger.exception("Could not claim a job")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wakeup.wait(), self._poll_interval_seconds)

    def _on_task_done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        self._wakeup.set()

    async def _execute(self, job_id: uuid.UUID) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return
            attempts, job_type = job.attempts, job.job_type
            with (
                log_context(
                    job_id=str(job_id),
                    project_id=str(job.project_id) if job.project_id else None,
                    series_id=str(job.series_id) if job.series_id else None,
                ),
                collect_usage() as usages,
            ):
                try:
                    # Its providers are paid with the job owner's key (M22).
                    context = await bind_owner_key(session, job, self._context)
                    await self._handlers[job_type](session, job, context)
                    mark_job_succeeded(job)
                    # M38 (M23): what it wrote is counted again by the storage sweeper.
                    if writes_files(job_type):
                        await mark_stale(session, job.owner_id)
                    await session.commit()
                except JobWait as wait:
                    await session.rollback()
                    await self._record_costs(job_id, usages)
                    await self._record_wait(job_id, wait)
                    return
                except (ProviderError, JobFailed, FfmpegError) as error:
                    await session.rollback()
                    await self._record_costs(job_id, usages)
                    if is_rate_limited(error) and await self._wait_for_rate_limit(job_id):
                        return
                    if isinstance(error, FfmpegError):
                        # The same inputs fail the same way: never retried. Its stderr tail
                        # (redacted with the error) says why; the message names the reason.
                        logger.warning(
                            "Job %s failed: %s\nffmpeg stderr (tail):\n%s",
                            job_type,
                            error,
                            error.details.get("stderr") or "(none)",
                        )
                    else:
                        logger.warning("Job %s failed: %s", job_type, error)
                    await self._record_failure(job_id, error, is_retryable=False)
                    return
                except Exception as error:
                    logger.exception("Job %s raised an unexpected error", job_type)
                    await session.rollback()
                    await self._record_costs(job_id, usages)
                    await self._record_failure(
                        job_id, error, is_retryable=attempts < self._max_attempts
                    )
                    return
                await self._record_costs(job_id, usages)
                await self._settle(job_id)
                logger.info("Job %s succeeded", job_type)

    async def _record_costs(self, job_id: uuid.UUID, usages: list[Usage]) -> None:
        """Every billed call of the job goes into the cost ledger, success or failure, in
        its own transaction. A failure here is logged, never raised (the job's outcome is
        what matters to the user)."""
        if not usages:
            return
        try:
            async with self._sessionmaker() as session:
                job = await get_job(session, job_id)
                await record_usages(session, job, usages, self._context.gemini_prices)
                await session.commit()
        except Exception:
            logger.exception("Could not record the cost of job %s", job_id)

    async def _settle(self, job_id: uuid.UUID, *, is_our_failure: bool = False) -> None:
        """M42: charge the finished job's credits (after its costs and any cancelled
        operation's GPU time are recorded). Logged, never raised: the billing sweeper
        settles whatever is left. M50: a job that failed on our side and was charged less
        than it held queues "Your credits are back"."""
        try:
            async with self._sessionmaker() as session:
                settlement = await credits.settle_job(session, job_id, credits.current_pricing())
                if is_our_failure and settlement is not None:
                    await email_service.queue_credits_returned(
                        session, job_id, settlement.held - settlement.charged
                    )
                await session.commit()
        except Exception:
            logger.exception("Could not settle the credits of job %s", job_id)

    async def _wait_for_rate_limit(self, job_id: uuid.UUID) -> bool:
        """M42 G4: back to the queue with backoff; False when the job should fail."""
        try:
            async with self._sessionmaker() as session:
                job = await get_job(session, job_id)
                if not wait_for_rate_limit(job):
                    return False
                # M43: the admin panel's providers page counts today's 429s.
                engine = job_engine(job.job_type, job.payload)
                session.add(
                    ProviderThrottle(
                        provider=engine.value if engine is not None else "other", job_id=job.id
                    )
                )
                await session.commit()
                return True
        except Exception:
            logger.exception("Could not put rate-limited job %s back in the queue", job_id)
            return False

    async def _record_wait(self, job_id: uuid.UUID, wait: JobWait) -> None:
        """The job waits on a long-running operation: back to the queue, no attempt used."""
        try:
            async with self._sessionmaker() as session:
                job = await get_job(session, job_id)
                wait_for_job(job, delay_seconds=wait.delay_seconds, reason=wait.reason)
                await session.commit()
        except Exception:
            # The job stays `running`; crash recovery picks it up on the next start.
            logger.exception("Could not put waiting job %s back in the queue", job_id)

    async def _record_failure(
        self, job_id: uuid.UUID, error: Exception, *, is_retryable: bool
    ) -> None:
        """Requeue with backoff or fail, in a fresh session (the job's one may be unusable)."""
        try:
            async with self._sessionmaker() as session:
                job = await get_job(session, job_id)
                if is_retryable:
                    delay_seconds = retry_delay_seconds(
                        job.attempts, base_delay_seconds=self._retry_base_delay_seconds
                    )
                    requeue_job(job, error, delay_seconds=delay_seconds)
                else:
                    await fail_job(session, job, error)
                job_type, target_id = job.job_type, job.target_id
                await session.commit()
        except Exception:
            # The job stays `running`; crash recovery picks it up on the next start.
            logger.exception("Could not record the failure of job %s", job_id)
            return
        if not is_retryable:
            await self._cancel_operations(job_id, job_type, target_id)
            # A `JobFailed` is the job's own inputs or state (or a cancel), not our side.
            await self._settle(job_id, is_our_failure=not isinstance(error, JobFailed))

    async def _cancel_operations(
        self, job_id: uuid.UUID, job_type: JobType, target_id: uuid.UUID | None
    ) -> None:
        """A clip or sound job failed for good: stop its compute-billed operations (M25,
        M31). Best effort, logged, never raised."""
        if job_type is JobType.generate_ambience:
            await self._cancel_sound(job_id)
            return
        if job_type is not JobType.generate_clip or target_id is None:
            return
        try:
            async with self._sessionmaker() as session:
                await cancel_abandoned_operations(
                    session,
                    target_id,
                    video_providers=self._context.video_providers,
                    pricing=self._context.video_pricing,
                    reason="The clip's job failed, so its generation was cancelled.",
                )
        except Exception:
            logger.exception("Could not cancel the video operations of job %s", job_id)

    async def _cancel_sound(self, job_id: uuid.UUID) -> None:
        try:
            async with self._sessionmaker() as session:
                await cancel_abandoned_sound(
                    session,
                    job_id,
                    video_providers=self._context.video_providers,
                    pricing=self._context.video_pricing,
                    reason="The sound's job failed, so its generation was cancelled.",
                )
        except Exception:
            logger.exception("Could not cancel the sound operation of job %s", job_id)
