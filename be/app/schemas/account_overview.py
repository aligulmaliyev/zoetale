"""The signed-in user's account-wide views: jobs, spending by month, the Home counts, and
recent events (`services/account_overview.py`)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.db.enums import CostKind, JobStatus, JobType, VoiceReplacementReason
from app.schemas.video import Money
from app.services.account_overview import (
    AccountEvent,
    AccountJob,
    AccountOverview,
    AccountSpending,
    EventKind,
    MonthSpending,
    WorkReference,
)


class WorkReferenceRead(BaseModel):
    """Where a job or an event belongs (null fields: it has no such part)."""

    project_id: uuid.UUID | None = Field(description="The narration project or episode.")
    project_title: str | None
    series_id: uuid.UUID | None = Field(
        description="The series of the job, or of its episode; also the character library."
    )
    series_title: str | None
    is_library: bool = Field(description="The series is the user's character library.")
    episode_number: int | None = Field(
        description="Episodes: its number in the series (by creation, as in exports)."
    )
    scene_id: uuid.UUID | None = Field(
        description="The scene its target belongs to (a scene's image, audio, clip, line "
        "audio, or the scene itself); null otherwise."
    )

    @classmethod
    def _reference_fields(cls, reference: WorkReference) -> dict[str, Any]:
        return {
            "project_id": reference.project_id,
            "project_title": reference.project_title,
            "series_id": reference.series_id,
            "series_title": reference.series_title,
            "is_library": reference.is_library,
            "episode_number": reference.episode_number,
            "scene_id": reference.scene_id,
        }


class AccountJobRead(WorkReferenceRead):
    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    progress_percent: int | None = Field(description="Render jobs: 0-100 while running.")
    target_id: uuid.UUID | None
    estimated_cost_usd: Money | None = Field(
        description="Queued or running paid work: the reservation still held against the "
        "series' limit (the estimate less what it has already recorded as spent). Null "
        "for free or finished work."
    )
    queue_position: int | None = Field(
        description="1-based place among the user's queued jobs that can start now, in the "
        "order the runner starts them (oldest first). Null when running, finished, or "
        "queued for later (a retry's backoff, or a clip or sound polling its generation)."
    )
    eta_seconds: int | None = Field(
        description="An estimate, not a promise: seconds left, from the median run time of "
        "the user's last 20 succeeded jobs of the same type (clips: per provider, per "
        "planned output second, times this clip's planned seconds), less the time already "
        "under way; at least 0. Null with fewer than 3 such jobs, and for finished jobs."
    )
    wait_count: int = Field(
        description="Times it went back to the queue to wait (clips and sounds: polling "
        "their generation, or waiting for a video slot); above 0 it may be under way "
        "while `queued`."
    )
    error_message: str | None
    created_at: datetime
    started_at: datetime | None = Field(description="Its latest start (each poll restarts it).")
    finished_at: datetime | None

    @classmethod
    def from_job(cls, job: AccountJob) -> "AccountJobRead":
        return cls(
            **cls._reference_fields(job.reference),
            id=job.id,
            job_type=job.job_type,
            status=job.status,
            progress_percent=job.progress_percent,
            target_id=job.target_id,
            estimated_cost_usd=(
                float(job.estimated_cost_usd) if job.estimated_cost_usd is not None else None
            ),
            queue_position=job.queue_position,
            eta_seconds=job.eta_seconds,
            wait_count=job.wait_count,
            error_message=job.error_message,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


class AccountJobList(BaseModel):
    jobs: list[AccountJobRead] = Field(
        description="`active`: queued and running, oldest first (at most 100); `recent`: "
        "the last 20 finished, newest first."
    )


class KindSpendingRead(BaseModel):
    kind: CostKind
    spent_usd: Money


class MonthSpendingRead(BaseModel):
    month: str = Field(description="The calendar month (UTC), `YYYY-MM`.")
    spent_usd: Money = Field(description="Every kind together (known prices only).")
    by_kind: list[KindSpendingRead] = Field(description="Every cost kind, in a fixed order.")
    unknown_price_kinds: list[CostKind] = Field(
        description="Kinds of this month's calls whose price is unknown and not in the sums."
    )

    @classmethod
    def from_month(cls, month: MonthSpending) -> "MonthSpendingRead":
        return cls(
            month=f"{month.month.year:04d}-{month.month.month:02d}",
            spent_usd=float(month.spent_usd),
            by_kind=[
                KindSpendingRead(kind=kind, spent_usd=float(spent))
                for kind, spent in month.by_kind.items()
            ],
            unknown_price_kinds=month.unknown_price_kinds,
        )


class AccountSpendingRead(BaseModel):
    """What the user's paid generations cost, by calendar month (UTC) and kind."""

    months: list[MonthSpendingRead] = Field(description="Oldest first; the current month last.")
    current_month_usd: Money
    unknown_price_kinds: list[CostKind] = Field(
        description="Kinds of calls in these months whose price is unknown and not in the "
        "sums (Voice Design has no published price)."
    )

    @classmethod
    def from_spending(cls, spending: AccountSpending) -> "AccountSpendingRead":
        return cls(
            months=[MonthSpendingRead.from_month(month) for month in spending.months],
            current_month_usd=float(spending.current_month_usd),
            unknown_price_kinds=spending.unknown_price_kinds,
        )


class ProjectCountsRead(BaseModel):
    """The overview's counts of one narration project or episode."""

    project_id: uuid.UUID
    review: int
    stale: int
    failed: int


class AccountOverviewRead(BaseModel):
    """The Home counts over the user's narration projects and episodes in progress."""

    review: int = Field(description="Scripts and current assets waiting for approval.")
    stale: int = Field(
        description="Current scene images, scene audio, line audio, clips, and renders in "
        "`draft` that have a file (made, then invalidated)."
    )
    failed: int = Field(
        description="Current assets in `failed`, plus the user's jobs that failed in the "
        "last 7 days (a job is not counted again for its failed asset)."
    )
    running: int = Field(description="The user's queued and running jobs.")
    projects: list[ProjectCountsRead] = Field(
        description="`review`, `stale`, and `failed` per narration project or episode, only "
        "those with one of them (a failed series or account job is in no project)."
    )

    @classmethod
    def from_overview(cls, overview: AccountOverview) -> "AccountOverviewRead":
        return cls(
            review=overview.review,
            stale=overview.stale,
            failed=overview.failed,
            running=overview.running,
            projects=[
                ProjectCountsRead(
                    project_id=item.project_id,
                    review=item.review,
                    stale=item.stale,
                    failed=item.failed,
                )
                for item in overview.projects
            ],
        )


class AccountEventRead(WorkReferenceRead):
    id: uuid.UUID = Field(description="The job's or the voice replacement's id.")
    kind: EventKind
    occurred_at: datetime
    job_type: JobType | None = Field(description="Job events: the label key.")
    reason: VoiceReplacementReason | None = Field(
        description="Voice replacements: why the voice changed."
    )
    target_id: uuid.UUID | None
    error_message: str | None = Field(description="Failed jobs only.")
    character_name: str | None = Field(
        description="Voice replacements: the character (null: the narrator)."
    )
    previous_voice: str | None
    new_voice: str | None
    is_unresolved: bool = Field(
        default=False,
        description="M36, failed jobs: the failure still stands (its asset is still the "
        "current, failed version, or nothing of the same kind succeeded since).",
    )

    @classmethod
    def from_event(cls, event: AccountEvent) -> "AccountEventRead":
        return cls(
            **cls._reference_fields(event.reference),
            id=event.id,
            kind=event.kind,
            occurred_at=event.occurred_at,
            job_type=event.job_type,
            reason=event.reason,
            target_id=event.target_id,
            error_message=event.error_message,
            character_name=event.character_name,
            previous_voice=event.previous_voice,
            new_voice=event.new_voice,
            is_unresolved=event.is_unresolved,
        )


class AccountEventList(BaseModel):
    events: list[AccountEventRead] = Field(description="Newest first.")
