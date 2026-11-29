import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import JobStatus, JobType


class Job(IdMixin, OwnedMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("job_type", JobType),
        enum_check("status", JobStatus),
        CheckConstraint("progress_percent BETWEEN 0 AND 100", name="progress_percent_range"),
        # Project work (scenes, lines, renders) or series work (characters), never both;
        # neither for account work (voice samples), which belongs to its owner only.
        CheckConstraint("num_nonnulls(project_id, series_id) <= 1", name="one_owner"),
        # The worker's claim query: oldest queued jobs first.
        Index("ix_jobs_status_created_at", "status", "created_at"),
    )

    job_type: Mapped[JobType] = mapped_column(TextEnum(JobType))
    status: Mapped[JobStatus] = mapped_column(
        TextEnum(JobStatus), default=JobStatus.queued, server_default=JobStatus.queued
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    target_id: Mapped[uuid.UUID | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Small outputs that are not assets (a character draft); null for most jobs.
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A queued job is not claimed before this time (retry backoff).
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Times a job went back to the queue to poll a long-running operation (never an attempt).
    wait_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # What the paid work of the job was estimated to cost when queued (the series budget
    # counts queued and running jobs with it); null for free work.
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    # M42: the credits held for the job while it is queued or running, and when its
    # credits were settled (released and charged) after it ended.
    reserved_credits: Mapped[int | None] = mapped_column(Integer)
    credits_settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Render progress (0-100) while running; NULL until the handler reports any.
    progress_percent: Mapped[int | None] = mapped_column(SmallInteger)
