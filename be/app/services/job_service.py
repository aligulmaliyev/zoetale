"""The DB-backed job queue (CLAUDE.md §9): create, claim, finish, retry, fail, recover.

Status changes go through `state_machine`. Functions that claim or recover commit
themselves; the others leave the transaction to the caller.
"""

import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import Select, and_, case, func, or_, select, text, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.enums import ContentStatus, EntitlementKey, JobStatus, JobType, UserStatus
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    CompilationRenderAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.compilation import Compilation
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.short import ShortVideo
from app.db.models.user import User
from app.errors import NotFoundError, ProviderTransientError
from app.services.asset_versions import format_error_message, mark_failed
from app.services.entitlements import DefaultLimits, entitlement_sql
from app.services.generation_access import (
    PLATFORM_ENGINE_PAYLOAD_KEY,
    PROVIDER_JOB_TYPES,
    check_can_queue,
)
from app.services.ownership import is_visible
from app.services.project_loading import get_project, get_series, get_series_scope
from app.services.state_machine import Asset, StatusScope, set_job_status, set_short_status

logger = logging.getLogger(__name__)

ACTIVE_JOB_STATUSES: tuple[JobStatus, ...] = (JobStatus.queued, JobStatus.running)
RECENT_JOBS_LIMIT = 100

# The asset a job produces; its `target_id` points at a row of this model. (A voice
# preview's `target_id` is its character: a preview is not an asset.) Character design
# jobs belong to a series (`series_id`), the others to a project.
TARGET_MODELS: dict[JobType, type[Asset]] = {
    JobType.generate_image: ImageAsset,
    JobType.generate_audio: AudioAsset,
    JobType.render_video: RenderAsset,
    JobType.generate_character_design: CharacterDesignAsset,
    JobType.generate_line_audio: LineAudioAsset,
    JobType.generate_clip: VideoClipAsset,
    JobType.make_camera_clip: VideoClipAsset,
    JobType.trim_clip: VideoClipAsset,
    JobType.import_clip: VideoClipAsset,
    JobType.render_compilation: CompilationRenderAsset,
}


def _now() -> datetime:
    return datetime.now(UTC)


def create_job(
    session: AsyncSession,
    owner: Project | Series,
    job_type: JobType,
    *,
    target_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    platform_engine: bool = False,
) -> Job:
    """Add a queued job to the session; the caller commits it with the work it describes.

    Project work (scenes, lines, renders) belongs to the project, character work to the
    series; the job belongs to its owner's user. In a request, provider work needs the
    user's key (`409 api_key_required`, `generation_access`); work for a platform engine
    (M25) needs an allowed role instead (`403 engine_not_allowed`) and is marked so in its
    payload.
    """
    check_can_queue(job_type, platform_engine=platform_engine, payload=payload)
    job_payload = dict(payload or {})
    if platform_engine:
        job_payload[PLATFORM_ENGINE_PAYLOAD_KEY] = True
    job = Job(
        owner_id=owner.owner_id,
        job_type=job_type,
        project_id=owner.id if isinstance(owner, Project) else None,
        series_id=owner.id if isinstance(owner, Series) else None,
        target_id=target_id,
        payload=job_payload,
    )
    session.add(job)
    return job


def create_account_job(
    session: AsyncSession,
    owner_id: uuid.UUID,
    job_type: JobType,
    *,
    payload: dict[str, Any] | None = None,
) -> Job:
    """Add a queued job that belongs to its user only (no project, no series), e.g. a voice
    sample; the caller commits it. Provider work needs the user's key, as for any job."""
    check_can_queue(job_type, payload=payload)
    job = Job(owner_id=owner_id, job_type=job_type, payload=payload or {})
    session.add(job)
    return job


async def get_visible_job(session: AsyncSession, job_id: uuid.UUID) -> Job:
    """A job of the current user (404 for another user's, like a missing one)."""
    job = await get_job(session, job_id)
    if not is_visible(job.owner_id):
        raise NotFoundError("Job not found.", {"job_id": str(job_id)})
    return job


async def get_job(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id, populate_existing=True)
    if job is None:
        raise NotFoundError("Job not found.", {"job_id": str(job_id)})
    return job


async def list_project_jobs(
    session: AsyncSession, project_id: uuid.UUID, *, is_active_only: bool
) -> Sequence[Job]:
    statement = select(Job).where(Job.project_id == project_id)
    if is_active_only:
        statement = statement.where(Job.status.in_(ACTIVE_JOB_STATUSES))
    statement = statement.order_by(Job.created_at.desc()).limit(RECENT_JOBS_LIMIT)
    return (await session.scalars(statement)).all()


async def list_series_jobs(
    session: AsyncSession, series_id: uuid.UUID, *, is_active_only: bool
) -> Sequence[Job]:
    """Series-level jobs (character designs, voice previews), newest first."""
    statement = select(Job).where(Job.series_id == series_id)
    if is_active_only:
        statement = statement.where(Job.status.in_(ACTIVE_JOB_STATUSES))
    statement = statement.order_by(Job.created_at.desc()).limit(RECENT_JOBS_LIMIT)
    return (await session.scalars(statement)).all()


async def has_active_job_in_series(session: AsyncSession, series_id: uuid.UUID) -> bool:
    """Whether any job of the series or of one of its episodes is queued or running."""
    episode_ids = select(Project.id).where(Project.series_id == series_id)
    statement = select(Job.id).where(
        Job.status.in_(ACTIVE_JOB_STATUSES),
        (Job.series_id == series_id) | Job.project_id.in_(episode_ids),
    )
    return await session.scalar(statement.limit(1)) is not None


async def has_active_job(
    session: AsyncSession, project_id: uuid.UUID, job_type: JobType | None = None
) -> bool:
    statement = select(Job.id).where(
        Job.project_id == project_id, Job.status.in_(ACTIVE_JOB_STATUSES)
    )
    if job_type is not None:
        statement = statement.where(Job.job_type == job_type)
    return await session.scalar(statement.limit(1)) is not None


# One transaction-level advisory lock serialises claims, so two claimers never both take a
# user's last free slot (a row lock cannot: the running jobs they count are not locked).
_CLAIM_LOCK_KEY = 17_172_038


# M42 G3: the provider group a job's running copy counts against (the platform's shared
# quotas). Null: no shared provider (renders, imports, exports, checks run on ffmpeg only).
_PLATFORM = Job.payload["platform_engine"].astext == "true"
_GEMINI_JOB_TYPES = [job_type.value for job_type in PROVIDER_JOB_TYPES]
PROVIDER_GROUP = case(
    (and_(Job.job_type == JobType.generate_clip, _PLATFORM), "runpod"),
    (
        and_(
            Job.job_type == JobType.generate_ambience,
            Job.payload["provider"].astext == "runpod_foley",
        ),
        "runpod",
    ),
    (
        and_(
            Job.job_type == JobType.generate_ambience,
            Job.payload["provider"].astext == "elevenlabs_sfx",
        ),
        "elevenlabs",
    ),
    (and_(Job.job_type.in_(_GEMINI_JOB_TYPES), _PLATFORM), "elevenlabs"),
    (Job.job_type.in_(_GEMINI_JOB_TYPES), "gemini"),
    else_=None,
)


async def full_provider_groups(session: AsyncSession, caps: Mapping[str, int]) -> list[str]:
    """The provider groups whose running jobs reached their cap (0 = no cap)."""
    if not any(cap > 0 for cap in caps.values()):
        return []
    rows = (
        await session.execute(
            select(PROVIDER_GROUP, func.count())
            .where(Job.status == JobStatus.running)
            .group_by(PROVIDER_GROUP)
        )
    ).all()
    running = {group: count for group, count in rows if group is not None}
    return [group for group, cap in caps.items() if cap > 0 and running.get(group, 0) >= cap]


async def claim_next_job(
    session: AsyncSession,
    *,
    default_job_concurrency: int = DefaultLimits.job_concurrency,
    provider_caps: Mapping[str, int] | None = None,
    paused_groups: Sequence[str] = (),
) -> Job | None:
    """Claim the next ready queued job fairly and mark it running; commits.

    M38 (M23): among queued ready jobs of active users whose running jobs are under their
    limit (`entitlements`: their own, else `default_job_concurrency`), the job of the user
    with the fewest running jobs, then the oldest. `FOR UPDATE SKIP LOCKED` makes claimers
    skip each other's rows, and the status change is committed before the handler runs,
    so a job is claimed only once.
    """
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _CLAIM_LOCK_KEY})
    running_job = aliased(Job)
    running = (
        select(func.count())
        .select_from(running_job)
        .where(running_job.owner_id == Job.owner_id, running_job.status == JobStatus.running)
        .correlate(Job)
        .scalar_subquery()
    )
    limit = entitlement_sql(
        EntitlementKey.job_concurrency,
        override=User.job_concurrency,
        default=default_job_concurrency,
    )
    # M42: a plan's queue priority first (Pro), then fewest running, then oldest.
    priority = entitlement_sql(EntitlementKey.priority, override=None, default=0)
    full = await full_provider_groups(session, provider_caps or {})
    # M43: an engine an admin turned off counts as full: its jobs wait.
    full = sorted({*full, *paused_groups})
    statement = (
        select(Job)
        # M38: a disabled user's (or one being deleted) queued jobs never start.
        .join(User, User.id == Job.owner_id)
        .where(
            Job.status == JobStatus.queued,
            Job.run_after <= func.now(),
            User.status == UserStatus.active,
            running < limit,
            # M42 G3: no job of a provider group at its shared cap.
            or_(PROVIDER_GROUP.is_(None), PROVIDER_GROUP.not_in(full)) if full else true(),
        )
        # M36: jobs queued together (one `created_at`) in the order their `run_after` gives
        # (clips: scene order).
        .order_by(priority.desc(), running, Job.created_at, Job.run_after)
        .limit(1)
        .with_for_update(of=Job, skip_locked=True)
    )
    return await _claim(session, statement)


async def claim_job(session: AsyncSession, job_id: uuid.UUID) -> Job | None:
    """Claim one given job if it is still queued (nobody else took it); commits. A script
    running only its own jobs (`scripts/fill_character_descriptions.py`) uses it, so it
    never runs anyone else's queued work."""
    statement = (
        select(Job)
        .where(Job.id == job_id, Job.status == JobStatus.queued)
        .with_for_update(skip_locked=True)
    )
    return await _claim(session, statement)


async def _claim(session: AsyncSession, statement: Select[Job]) -> Job | None:
    job = (await session.execute(statement)).scalar_one_or_none()
    if job is None:
        await session.rollback()
        return None
    set_job_status(job, JobStatus.running)
    job.attempts += 1
    job.started_at = _now()
    job.finished_at = None
    # A retry starts from scratch; never show the previous attempt's progress.
    job.progress_percent = None
    await session.commit()
    return job


async def set_job_progress(session: AsyncSession, job_id: uuid.UUID, percent: int) -> None:
    """Record a running job's progress (0-100); does not commit.

    A single-row UPDATE without a lock on anything else; ignored once the job left `running`.
    """
    await session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.running)
        .values(progress_percent=percent)
    )


def mark_job_succeeded(job: Job) -> None:
    set_job_status(job, JobStatus.succeeded)
    job.error_message = None
    job.finished_at = _now()


def requeue_job(job: Job, error: BaseException | str, *, delay_seconds: float) -> None:
    """Put a running job back in the queue, claimable after `delay_seconds`."""
    set_job_status(job, JobStatus.queued)
    job.error_message = error if isinstance(error, str) else format_error_message(error)
    job.run_after = _now() + timedelta(seconds=delay_seconds)


def wait_for_job(job: Job, *, delay_seconds: float, reason: str) -> None:
    """A running job waiting on a long-running operation goes back to the queue until
    `delay_seconds` from now. The claim counted an attempt; waiting is not one."""
    set_job_status(job, JobStatus.queued)
    job.attempts = max(0, job.attempts - 1)
    job.wait_count += 1
    job.error_message = None
    job.run_after = _now() + timedelta(seconds=delay_seconds)
    logger.info("Job %s waits %.0fs: %s", job.id, delay_seconds, reason)


# M42 G4: a provider's 429 that survived its own retries waits in the queue (the shared
# platform key's quota clears) instead of failing: 30, 60, 120, 240, 480 s, at most 5 times.
RATE_LIMIT_WAITS_KEY = "rate_limit_waits"
RATE_LIMIT_BASE_DELAY_SECONDS = 30
RATE_LIMIT_MAX_WAITS = 5
# Jobs that start paid operations keep their own start-once rules (never requeued here).
_OPERATION_JOB_TYPES = frozenset({JobType.generate_clip, JobType.generate_ambience})


def is_rate_limited(error: BaseException) -> bool:
    return isinstance(error, ProviderTransientError) and error.details.get("status_code") == 429


def wait_for_rate_limit(job: Job) -> bool:
    """Put a rate-limited job back in the queue with backoff; False when it has waited
    enough (or keeps its own rules) and should fail."""
    waits = int(job.payload.get(RATE_LIMIT_WAITS_KEY, 0) or 0)
    if job.job_type in _OPERATION_JOB_TYPES or waits >= RATE_LIMIT_MAX_WAITS:
        return False
    job.payload = {**job.payload, RATE_LIMIT_WAITS_KEY: waits + 1}
    wait_for_job(
        job,
        delay_seconds=RATE_LIMIT_BASE_DELAY_SECONDS * 2**waits,
        reason="the provider is rate limited",
    )
    return True


async def fail_job(session: AsyncSession, job: Job, error: BaseException | str) -> None:
    """Mark the job failed and its target asset (if still generating) failed with it."""
    message = error if isinstance(error, str) else format_error_message(error)
    set_job_status(job, JobStatus.failed)
    job.error_message = message
    job.finished_at = _now()

    if job.job_type is JobType.render_short and job.target_id is not None:
        # A short is no versioned asset; it fails with its job.
        short = await session.get(ShortVideo, job.target_id, populate_existing=True)
        if short is not None and short.status is ContentStatus.generating:
            set_short_status(short, ContentStatus.failed)
            short.error_message = message
        return
    if job.job_type in (JobType.import_music, JobType.generate_music):
        # A music track is no versioned asset; it fails with its job.
        from app.services.music_service import fail_track

        await fail_track(session, job, message)
        return
    target_model = TARGET_MODELS.get(job.job_type)
    if target_model is None or job.target_id is None:
        return
    if job.job_type is JobType.render_compilation:
        # Nothing depends on a compilation render; the series lock orders the change.
        await get_series(session, _owner_series_id(job), for_update=True)
        render = await session.get(CompilationRenderAsset, job.target_id, populate_existing=True)
        if render is not None and render.status is ContentStatus.generating:
            compilation = await session.get(
                Compilation, render.compilation_id, populate_existing=True
            )
            if compilation is not None:
                mark_failed(compilation, render, RuntimeError(message))
        return
    scope: StatusScope
    if job.series_id is not None:
        scope = await get_series_scope(session, job.series_id, for_update=True)
    elif job.project_id is not None:
        scope = await get_project(session, job.project_id, for_update=True)
    else:
        return
    asset = cast(Asset | None, await session.get(target_model, job.target_id))
    if asset is not None and asset.status is ContentStatus.generating:
        mark_failed(scope, asset, RuntimeError(message))


def _owner_series_id(job: Job) -> uuid.UUID:
    if job.series_id is None:
        raise ValueError(f"Job {job.id} ({job.job_type}) has no series.")
    return job.series_id


async def recover_interrupted_jobs(session: AsyncSession, *, max_attempts: int) -> list[Job]:
    """On startup: jobs left `running` by a crash go back to `queued`; commits.

    A job that already used `max_attempts` fails instead (with its target asset).
    Returns the recovered jobs.
    """
    statement = select(Job).where(Job.status == JobStatus.running).with_for_update()
    jobs = list((await session.scalars(statement)).all())
    for job in jobs:
        if job.attempts >= max_attempts:
            await fail_job(
                session, job, f"The job was interrupted {job.attempts} times; giving up."
            )
        else:
            requeue_job(job, "The job was interrupted and will run again.", delay_seconds=0)
    await session.commit()
    return jobs
