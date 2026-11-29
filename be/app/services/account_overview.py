"""Account-wide views of the signed-in user's work (the Home strip, the jobs tray, the
spend button): their jobs with queue positions and estimated times, their spending by
month, the counts of what waits for them, and a feed of recent events.

Read-only. Every query is filtered by the `owner_id` it is given (the route passes the
signed-in user's id), so another user's rows are never counted or listed. Counts are
aggregated in SQL over current rows; no project graph is loaded.
"""

import statistics
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    Select,
    and_,
    case,
    exists,
    extract,
    false,
    func,
    literal_column,
    select,
    true,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import Subquery

from app.db.enums import (
    ContentStatus,
    CostKind,
    JobStatus,
    JobType,
    ProjectStage,
    RegenerateReasonCode,
    VideoProviderName,
    VoiceReplacementReason,
)
from app.db.models.asset import (
    AudioAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.dialogue_line import DialogueLine
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.voice_replacement import VoiceReplacement
from app.services.export_service import episode_numbers_of
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.services.regenerate_reasons import PAYLOAD_KEY
from app.services.spending import held_reservation

# The jobs tray: at most this many active jobs, and the last finished ones.
ACTIVE_JOBS_LIMIT = 100
RECENT_JOBS_LIMIT = 20
# Estimated times: the median of the user's latest succeeded runs, from at least a few.
ETA_SAMPLE_SIZE = 20
ETA_MIN_SAMPLES = 3
# The overview counts jobs that failed this recently.
FAILED_JOBS_DAYS = 7
# Jobs that go back to the queue while they poll a long-running operation (`JobWait`):
# every poll claims them again and resets `started_at`, so their run time is counted from
# `created_at` (queueing, slot waits, and every poll included).
POLLING_JOB_TYPES = frozenset({JobType.generate_clip, JobType.generate_ambience})
_FINISHED = (JobStatus.succeeded, JobStatus.failed)

JobListKind = Literal["active", "recent"]
EventKind = Literal["job_succeeded", "job_failed", "voice_replaced"]


def _now() -> datetime:
    return datetime.now(UTC)


# --- Pure helpers ----------------------------------------------------------------------------


def remaining_seconds(
    samples: Sequence[float], *, elapsed_seconds: float, scale: float = 1.0
) -> int | None:
    """An estimate of the seconds left: the median sample times `scale`, less what has
    already elapsed, never below 0; None with fewer than `ETA_MIN_SAMPLES` samples."""
    if len(samples) < ETA_MIN_SAMPLES:
        return None
    return max(0, round(statistics.median(samples) * scale - elapsed_seconds))


def month_starts(now: datetime, months: int) -> list[date]:
    """The first day of each of the last `months` calendar months (UTC), oldest first,
    the month of `now` last."""
    current = now.astimezone(UTC)
    index = current.year * 12 + current.month - 1
    return [
        date(year, month + 1, 1)
        for year, month in (divmod(index - back, 12) for back in range(months - 1, -1, -1))
    ]


def planned_seconds(segment_seconds: Sequence[int] | None) -> int:
    """A clip version's planned output length: the sum of its segments."""
    return sum(segment_seconds or [])


# --- What the rows refer to ------------------------------------------------------------------


@dataclass(frozen=True)
class WorkReference:
    """Where a job or an event belongs: its project (an episode: with its number in the
    series), its series, and the scene its target belongs to."""

    project_id: uuid.UUID | None
    project_title: str | None
    series_id: uuid.UUID | None
    series_title: str | None
    is_library: bool
    episode_number: int | None
    scene_id: uuid.UUID | None


@dataclass(frozen=True)
class _Titles:
    project_id: uuid.UUID | None
    project_title: str | None
    is_episode: bool
    series_id: uuid.UUID | None
    series_title: str | None
    is_library: bool


def _with_titles[*Ts](
    statement: Select[*Ts], project_column: Any, series_column: Any
) -> Select[*Ts]:
    """`statement` joined to the project and the series its row belongs to (an episode's
    series when the row names only the episode)."""
    return statement.outerjoin(Project, Project.id == project_column).outerjoin(
        Series, Series.id == func.coalesce(series_column, Project.series_id)
    )


_TITLE_COLUMNS = (
    Project.title.label("project_title"),
    Project.series_id.label("episode_series_id"),
    Series.id.label("any_series_id"),
    Series.title.label("series_title"),
    Series.is_library.label("is_library"),
)


def _titles(project_id: uuid.UUID | None, row: Any) -> _Titles:
    return _Titles(
        project_id=project_id,
        project_title=row.project_title,
        is_episode=row.episode_series_id is not None,
        series_id=row.any_series_id,
        series_title=row.series_title,
        is_library=bool(row.is_library),
    )


async def _scene_ids(
    session: AsyncSession, target_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """The scene of each target that is a scene's image, audio, clip, line audio, or the
    scene itself (a rewrite)."""
    if not target_ids:
        return {}
    ids = list(target_ids)
    rows = await session.execute(
        union_all(
            select(ImageAsset.id, ImageAsset.scene_id).where(ImageAsset.id.in_(ids)),
            select(AudioAsset.id, AudioAsset.scene_id).where(AudioAsset.id.in_(ids)),
            select(VideoClipAsset.id, VideoClipAsset.scene_id).where(VideoClipAsset.id.in_(ids)),
            select(LineAudioAsset.id, DialogueLine.scene_id)
            .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
            .where(LineAudioAsset.id.in_(ids)),
            select(Scene.id, Scene.id).where(Scene.id.in_(ids)),
        )
    )
    return {target_id: scene_id for target_id, scene_id in rows}


async def _references(
    session: AsyncSession,
    titles: Sequence[_Titles],
    targets: Sequence[uuid.UUID | None],
) -> list[WorkReference]:
    """The references of rows in order, with episode numbers and scenes in two queries."""
    episodes = {item.project_id for item in titles if item.is_episode and item.project_id}
    numbers = await episode_numbers_of(session, episodes)
    scene_targets = {
        target
        for item, target in zip(titles, targets, strict=True)
        if item.project_id is not None and target is not None
    }
    scenes = await _scene_ids(session, scene_targets)
    return [
        WorkReference(
            project_id=item.project_id,
            project_title=item.project_title,
            series_id=item.series_id,
            series_title=item.series_title,
            is_library=item.is_library,
            episode_number=numbers.get(item.project_id) if item.project_id else None,
            scene_id=(
                scenes.get(target) if item.project_id is not None and target is not None else None
            ),
        )
        for item, target in zip(titles, targets, strict=True)
    ]


# --- Jobs ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AccountJob:
    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    progress_percent: int | None
    reference: WorkReference
    target_id: uuid.UUID | None
    estimated_cost_usd: Decimal | None
    queue_position: int | None
    eta_seconds: int | None
    wait_count: int
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


def _job_rows(owner_id: uuid.UUID) -> Select[Any]:
    reservation = case(
        (
            and_(Job.status.in_(ACTIVE_JOB_STATUSES), Job.estimated_cost_usd.is_not(None)),
            held_reservation(),
        ),
        else_=None,
    ).label("reservation")
    statement = select(Job, reservation, *_TITLE_COLUMNS).where(Job.owner_id == owner_id)
    return _with_titles(statement, Job.project_id, Job.series_id)


async def _queue_positions(session: AsyncSession, owner_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Each of the user's queued jobs that can start now (`run_after` passed), numbered in
    the runner's claim order (oldest `created_at` first; the id breaks ties)."""
    position = func.row_number().over(order_by=(Job.created_at, Job.id))
    rows = await session.execute(
        select(Job.id, position).where(
            Job.owner_id == owner_id,
            Job.status == JobStatus.queued,
            Job.run_after <= func.now(),
        )
    )
    return {job_id: int(number) for job_id, number in rows}


def _run_seconds() -> Any:
    """A finished job's run time in seconds (polling jobs: from `created_at`)."""
    start = case((Job.job_type.in_(list(POLLING_JOB_TYPES)), Job.created_at), else_=Job.started_at)
    return extract("epoch", Job.finished_at - start)


def _latest_succeeded(owner_id: uuid.UUID) -> Any:
    return and_(
        Job.owner_id == owner_id,
        Job.status == JobStatus.succeeded,
        Job.finished_at.is_not(None),
        Job.started_at.is_not(None),
    )


async def _run_time_samples(
    session: AsyncSession, owner_id: uuid.UUID, job_types: Collection[JobType]
) -> dict[JobType, list[float]]:
    """The run times of the user's latest `ETA_SAMPLE_SIZE` succeeded jobs of each type."""
    if not job_types:
        return {}
    rank = func.row_number().over(partition_by=Job.job_type, order_by=Job.finished_at.desc())
    ranked = (
        select(Job.job_type, _run_seconds().label("seconds"), rank.label("rank"))
        .where(_latest_succeeded(owner_id), Job.job_type.in_(list(job_types)))
        .subquery()
    )
    rows = await session.execute(
        select(ranked.c.job_type, ranked.c.seconds).where(ranked.c.rank <= ETA_SAMPLE_SIZE)
    )
    samples: dict[JobType, list[float]] = {}
    for job_type, seconds in rows:
        samples.setdefault(JobType(job_type), []).append(float(seconds))
    return samples


async def _clip_rate_samples(
    session: AsyncSession, owner_id: uuid.UUID, providers: Collection[VideoProviderName]
) -> dict[VideoProviderName, list[float]]:
    """Seconds of run time per planned output second of the user's latest
    `ETA_SAMPLE_SIZE` succeeded clips of each provider."""
    if not providers:
        return {}
    rank = func.row_number().over(
        partition_by=VideoClipAsset.provider, order_by=Job.finished_at.desc()
    )
    ranked = (
        select(
            VideoClipAsset.provider.label("provider"),
            VideoClipAsset.segment_seconds.label("segment_seconds"),
            _run_seconds().label("seconds"),
            rank.label("rank"),
        )
        .join(VideoClipAsset, VideoClipAsset.id == Job.target_id)
        .where(
            _latest_succeeded(owner_id),
            Job.job_type == JobType.generate_clip,
            VideoClipAsset.provider.in_(list(providers)),
        )
        .subquery()
    )
    rows = await session.execute(
        select(ranked.c.provider, ranked.c.segment_seconds, ranked.c.seconds).where(
            ranked.c.rank <= ETA_SAMPLE_SIZE
        )
    )
    samples: dict[VideoProviderName, list[float]] = {}
    for provider, segment_seconds, seconds in rows:
        output = planned_seconds(segment_seconds)
        if output > 0:
            samples.setdefault(VideoProviderName(provider), []).append(float(seconds) / output)
    return samples


@dataclass(frozen=True)
class _ClipPlan:
    provider: VideoProviderName
    seconds: int


async def _clip_plans(
    session: AsyncSession, clip_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, _ClipPlan]:
    if not clip_ids:
        return {}
    rows = await session.execute(
        select(VideoClipAsset.id, VideoClipAsset.provider, VideoClipAsset.segment_seconds).where(
            VideoClipAsset.id.in_(list(clip_ids))
        )
    )
    return {
        clip_id: _ClipPlan(VideoProviderName(provider), planned_seconds(segments))
        for clip_id, provider, segments in rows
    }


def _elapsed_seconds(job: Job, now: datetime) -> float:
    """How long the job has been under way, measured like its samples."""
    if job.job_type in POLLING_JOB_TYPES:
        start: datetime | None = job.created_at
    elif job.status is JobStatus.running:
        start = job.started_at
    else:
        return 0.0
    return max(0.0, (now - start).total_seconds()) if start is not None else 0.0


async def _eta_seconds(
    session: AsyncSession, owner_id: uuid.UUID, jobs: Sequence[Job], now: datetime
) -> dict[uuid.UUID, int | None]:
    clip_ids = {
        job.target_id
        for job in jobs
        if job.job_type is JobType.generate_clip and job.target_id is not None
    }
    plans = await _clip_plans(session, clip_ids)
    other_types = {job.job_type for job in jobs if job.job_type is not JobType.generate_clip}
    samples = await _run_time_samples(session, owner_id, other_types)
    rates = await _clip_rate_samples(session, owner_id, {plan.provider for plan in plans.values()})
    estimates: dict[uuid.UUID, int | None] = {}
    for job in jobs:
        elapsed = _elapsed_seconds(job, now)
        if job.job_type is JobType.generate_clip:
            plan = plans.get(job.target_id) if job.target_id is not None else None
            estimates[job.id] = (
                remaining_seconds(
                    rates.get(plan.provider, []), elapsed_seconds=elapsed, scale=plan.seconds
                )
                if plan is not None and plan.seconds > 0
                else None
            )
        else:
            estimates[job.id] = remaining_seconds(
                samples.get(job.job_type, []), elapsed_seconds=elapsed
            )
    return estimates


async def list_jobs(
    session: AsyncSession, owner_id: uuid.UUID, kind: JobListKind
) -> list[AccountJob]:
    """`active`: the user's queued and running jobs in claim order (oldest first), with
    queue positions, held reservations, and estimated times. `recent`: the last finished
    ones (succeeded or failed), newest first."""
    statement = _job_rows(owner_id)
    if kind == "active":
        statement = (
            statement.where(Job.status.in_(ACTIVE_JOB_STATUSES))
            .order_by(Job.created_at, Job.id)
            .limit(ACTIVE_JOBS_LIMIT)
        )
    else:
        statement = (
            statement.where(Job.status.in_(_FINISHED))
            .order_by(func.coalesce(Job.finished_at, Job.updated_at).desc(), Job.id)
            .limit(RECENT_JOBS_LIMIT)
        )
    rows = (await session.execute(statement)).all()
    jobs: list[Job] = [row.Job for row in rows]
    references = await _references(
        session,
        [_titles(row.Job.project_id, row) for row in rows],
        [row.Job.target_id for row in rows],
    )
    now = _now()
    positions: dict[uuid.UUID, int] = {}
    estimates: dict[uuid.UUID, int | None] = {}
    if kind == "active":
        positions = await _queue_positions(session, owner_id)
        estimates = await _eta_seconds(session, owner_id, jobs, now)
    return [
        AccountJob(
            id=job.id,
            job_type=job.job_type,
            status=job.status,
            progress_percent=job.progress_percent,
            reference=reference,
            target_id=job.target_id,
            estimated_cost_usd=(Decimal(row.reservation) if row.reservation is not None else None),
            queue_position=positions.get(job.id),
            eta_seconds=estimates.get(job.id),
            wait_count=job.wait_count,
            error_message=job.error_message,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )
        for job, row, reference in zip(jobs, rows, references, strict=True)
    ]


# --- Spending --------------------------------------------------------------------------------


@dataclass(frozen=True)
class MonthSpending:
    month: date
    spent_usd: Decimal
    by_kind: dict[CostKind, Decimal]
    unknown_price_kinds: list[CostKind]


@dataclass(frozen=True)
class AccountSpending:
    months: list[MonthSpending]
    current_month_usd: Decimal
    unknown_price_kinds: list[CostKind]


async def monthly_spending(
    session: AsyncSession, owner_id: uuid.UUID, *, months: int, now: datetime | None = None
) -> AccountSpending:
    """What the user's paid generations cost in each of the last `months` calendar months
    (UTC), by kind. A call whose price is unknown (`cost_usd` null: Voice Design) is never
    counted as $0: it is left out of the sums and its kind is named in
    `unknown_price_kinds` (of its month, and of the whole window)."""
    starts = month_starts(now or _now(), months)
    window_start = datetime(starts[0].year, starts[0].month, 1, tzinfo=UTC)
    # Constants as literals: GROUP BY must repeat the very same expression, and bound
    # parameters would make Postgres see two different ones.
    month = func.date_trunc(
        literal_column("'month'"),
        func.timezone(literal_column("'UTC'"), GenerationCost.created_at),
    )
    rows = await session.execute(
        select(
            month.label("month"),
            GenerationCost.kind,
            func.sum(GenerationCost.cost_usd),
            func.count().filter(GenerationCost.cost_usd.is_(None)),
        )
        .where(GenerationCost.owner_id == owner_id, GenerationCost.created_at >= window_start)
        .group_by(month, GenerationCost.kind)
    )
    spent: dict[tuple[date, CostKind], Decimal] = {}
    unknown: set[tuple[date, CostKind]] = set()
    for month_start, kind, total, unknown_count in rows:
        key = (date(month_start.year, month_start.month, 1), CostKind(kind))
        spent[key] = Decimal(total or 0)
        if unknown_count:
            unknown.add(key)
    result = [
        MonthSpending(
            month=start,
            spent_usd=sum((spent.get((start, kind), Decimal(0)) for kind in CostKind), Decimal(0)),
            by_kind={kind: spent.get((start, kind), Decimal(0)) for kind in CostKind},
            unknown_price_kinds=[kind for kind in CostKind if (start, kind) in unknown],
        )
        for start in starts
    ]
    unknown_kinds = {kind for _, kind in unknown}
    return AccountSpending(
        months=result,
        current_month_usd=result[-1].spent_usd,
        unknown_price_kinds=[kind for kind in CostKind if kind in unknown_kinds],
    )


# --- Overview counts -------------------------------------------------------------------------


@dataclass(frozen=True)
class ProjectCounts:
    """One narration project or episode in progress with something to show."""

    project_id: uuid.UUID
    review: int
    stale: int
    failed: int


@dataclass(frozen=True)
class AccountOverview:
    review: int
    stale: int
    failed: int
    running: int
    projects: list[ProjectCounts]


def _current_items(owner_id: uuid.UUID) -> Subquery:
    """One row per scene script and per current asset (scene image, scene audio, clip,
    line audio, render) of the user's narration projects and episodes in progress:
    `id`, `status`, `has_file`, `is_media` (false for scripts), `project_id`."""
    in_progress = select(Project.id).where(
        Project.owner_id == owner_id, Project.stage != ProjectStage.completed
    )
    scenes = select(Scene.id).where(Scene.project_id.in_(in_progress))

    def scene_assets(model: type[ImageAsset] | type[AudioAsset] | type[VideoClipAsset]) -> Any:
        return (
            select(model.id, model.status, model.file_path.is_not(None), true(), Scene.project_id)
            .join(Scene, Scene.id == model.scene_id)
            .where(model.is_current, model.scene_id.in_(scenes))
        )

    return union_all(
        select(
            Scene.id.label("id"),
            Scene.script_status.label("status"),
            false().label("has_file"),
            false().label("is_media"),
            Scene.project_id.label("project_id"),
        ).where(Scene.id.in_(scenes)),
        scene_assets(ImageAsset),
        scene_assets(AudioAsset),
        scene_assets(VideoClipAsset),
        select(
            LineAudioAsset.id,
            LineAudioAsset.status,
            LineAudioAsset.file_path.is_not(None),
            true(),
            Scene.project_id,
        )
        .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
        .join(Scene, Scene.id == DialogueLine.scene_id)
        .where(LineAudioAsset.is_current, DialogueLine.scene_id.in_(scenes)),
        select(
            RenderAsset.id,
            RenderAsset.status,
            RenderAsset.file_path.is_not(None),
            true(),
            RenderAsset.project_id,
        ).where(RenderAsset.is_current, RenderAsset.project_id.in_(in_progress)),
    ).subquery()


async def overview_counts(
    session: AsyncSession, owner_id: uuid.UUID, *, now: datetime | None = None
) -> AccountOverview:
    """The Home strip over the user's narration projects and episodes in progress:
    - `review`: scripts and current assets waiting for approval (`review_count`'s
      definition, counted in SQL);
    - `stale`: current assets in `draft` that have a file (made, then invalidated);
    - `failed`: what is still failed (M36): current assets in `failed`, plus the user's
      jobs without a target that failed in the last `FAILED_JOBS_DAYS` days and were not
      followed by a success of the same kind (`_unresolved_targetless`); a failed job whose
      asset was regenerated or restored since counts no more;
    - `running`: the user's queued and running jobs (any project, series, or account).

    `projects` has the first three per narration project or episode (only those with one
    of them); a failed series or account job counts in `failed` but in no project."""
    items = _current_items(owner_id)
    per_project = (
        await session.execute(
            select(
                items.c.project_id,
                func.count().filter(items.c.status == ContentStatus.pending_approval),
                func.count().filter(
                    items.c.is_media, items.c.status == ContentStatus.draft, items.c.has_file
                ),
                func.count().filter(items.c.is_media, items.c.status == ContentStatus.failed),
            )
            .select_from(items)
            .group_by(items.c.project_id)
        )
    ).all()
    since = (now or _now()) - timedelta(days=FAILED_JOBS_DAYS)
    failed_jobs = (
        await session.execute(
            select(Job.project_id, func.count(Job.id))
            .where(
                Job.owner_id == owner_id,
                Job.finished_at >= since,
                _unresolved_targetless(),
            )
            .group_by(Job.project_id)
        )
    ).all()
    counts: dict[uuid.UUID, list[int]] = {
        project_id: [int(review), int(stale), int(failed)]
        for project_id, review, stale, failed in per_project
    }
    failed_elsewhere = 0
    for project_id, count in failed_jobs:
        if project_id is None:
            failed_elsewhere += int(count)
        else:
            counts.setdefault(project_id, [0, 0, 0])[2] += int(count)
    running = await session.scalar(
        select(func.count(Job.id)).where(
            Job.owner_id == owner_id, Job.status.in_(ACTIVE_JOB_STATUSES)
        )
    )
    return AccountOverview(
        review=sum(review for review, _, _ in counts.values()),
        stale=sum(stale for _, stale, _ in counts.values()),
        failed=sum(failed for _, _, failed in counts.values()) + failed_elsewhere,
        running=int(running or 0),
        projects=[
            ProjectCounts(project_id=project_id, review=review, stale=stale, failed=failed)
            for project_id, (review, stale, failed) in sorted(
                counts.items(), key=lambda item: str(item[0])
            )
            if review or stale or failed
        ],
    )


def _unresolved_targetless() -> Any:
    """M36: a failed job without a target (a script, a draft, a sample) not followed by a
    succeeded job of the same kind for the same project or series."""
    later = aliased(Job)
    return and_(
        Job.status == JobStatus.failed,
        Job.target_id.is_(None),
        ~exists().where(
            later.owner_id == Job.owner_id,
            later.job_type == Job.job_type,
            later.status == JobStatus.succeeded,
            later.project_id.is_not_distinct_from(Job.project_id),
            later.series_id.is_not_distinct_from(Job.series_id),
            later.created_at > Job.created_at,
        ),
    )


async def _unresolved_failures(
    session: AsyncSession, owner_id: uuid.UUID, jobs: Sequence[Job]
) -> set[uuid.UUID]:
    """M36: which of these failed jobs are still unresolved: their target is a current
    asset still `failed`, or (no target) nothing of the same kind succeeded after them."""
    failed = [job for job in jobs if job.status is JobStatus.failed]
    if not failed:
        return set()
    items = _current_items(owner_id)
    still_failed: set[uuid.UUID] = set(
        (
            await session.scalars(
                select(items.c.id).where(
                    items.c.is_media,
                    items.c.status == ContentStatus.failed,
                    items.c.id.in_([job.target_id for job in failed if job.target_id]),
                )
            )
        ).all()
    )
    targetless = set(
        (
            await session.scalars(
                select(Job.id).where(
                    Job.id.in_([job.id for job in failed if job.target_id is None]),
                    _unresolved_targetless(),
                )
            )
        ).all()
    )
    return {job.id for job in failed if job.target_id in still_failed} | targetless


# --- Events ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class AccountEvent:
    id: uuid.UUID
    kind: EventKind
    occurred_at: datetime
    job_type: JobType | None
    reason: VoiceReplacementReason | None
    reference: WorkReference
    target_id: uuid.UUID | None
    error_message: str | None
    character_name: str | None
    previous_voice: str | None
    new_voice: str | None
    # M36: a failed job whose failure still stands (see `_unresolved_failures`).
    is_unresolved: bool = False


async def list_events(
    session: AsyncSession, owner_id: uuid.UUID, *, limit: int
) -> list[AccountEvent]:
    """The user's latest `limit` events, newest first: jobs that finished (succeeded or
    failed) and voice replacements (dismissed or not). Derived from existing rows."""
    job_rows = (
        await session.execute(
            _job_rows(owner_id)
            .where(Job.status.in_(_FINISHED))
            .order_by(func.coalesce(Job.finished_at, Job.updated_at).desc(), Job.id)
            .limit(limit)
        )
    ).all()
    replacement_rows = (
        await session.execute(
            _with_titles(
                select(VoiceReplacement, *_TITLE_COLUMNS),
                VoiceReplacement.project_id,
                VoiceReplacement.series_id,
            )
            .where(VoiceReplacement.owner_id == owner_id)
            .order_by(VoiceReplacement.created_at.desc(), VoiceReplacement.id)
            .limit(limit)
        )
    ).all()
    titles = [_titles(row.Job.project_id, row) for row in job_rows] + [
        _titles(row.VoiceReplacement.project_id, row) for row in replacement_rows
    ]
    targets = [row.Job.target_id for row in job_rows] + [None] * len(replacement_rows)
    references = await _references(session, titles, targets)
    unresolved = await _unresolved_failures(session, owner_id, [row.Job for row in job_rows])
    events: list[AccountEvent] = []
    for row, reference in zip(job_rows, references[: len(job_rows)], strict=True):
        job: Job = row.Job
        events.append(
            AccountEvent(
                id=job.id,
                kind="job_succeeded" if job.status is JobStatus.succeeded else "job_failed",
                # A finished job always has `finished_at`; older rows may lack it.
                occurred_at=job.finished_at or job.updated_at,
                job_type=job.job_type,
                reason=None,
                reference=reference,
                target_id=job.target_id,
                error_message=job.error_message if job.status is JobStatus.failed else None,
                character_name=None,
                previous_voice=None,
                new_voice=None,
                is_unresolved=job.id in unresolved,
            )
        )
    for row, reference in zip(replacement_rows, references[len(job_rows) :], strict=True):
        replacement: VoiceReplacement = row.VoiceReplacement
        events.append(
            AccountEvent(
                id=replacement.id,
                kind="voice_replaced",
                occurred_at=replacement.created_at,
                job_type=None,
                reason=replacement.reason,
                reference=reference,
                target_id=None,
                error_message=None,
                character_name=replacement.character_name,
                previous_voice=replacement.previous_voice,
                new_voice=replacement.new_voice,
            )
        )
    events.sort(key=lambda event: event.occurred_at, reverse=True)
    return events[:limit]


# --- M33 Q7: regenerations by reason ---------------------------------------------------------


async def regeneration_counts(
    session: AsyncSession, owner_id: uuid.UUID
) -> list[tuple[RegenerateReasonCode, int]]:
    """How often the user regenerated with each reason (from the jobs' payloads), most
    frequent first. Jobs of deleted projects are gone with them."""
    code = Job.payload[PAYLOAD_KEY]["code"].astext
    rows = await session.execute(
        select(code, func.count())
        .where(Job.owner_id == owner_id, Job.payload.has_key(PAYLOAD_KEY))
        .group_by(code)
    )
    counts = [
        (RegenerateReasonCode(value), int(count))
        for value, count in rows
        if value in RegenerateReasonCode.__members__
    ]
    return sorted(counts, key=lambda item: (-item[1], item[0].value))
