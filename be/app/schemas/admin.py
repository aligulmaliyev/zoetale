"""M38: the admin panel's API (`/api/v1/admin/*`, admins on the admin origin only)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.enums import (
    CostKind,
    JobStatus,
    JobType,
    ProjectFormat,
    ProjectStage,
    UserRole,
    UserStatus,
    WaitlistStatus,
)
from app.schemas.waitlist import EMAIL_PATTERN

JobState = Literal["active", "failed", "all"]
JobProvider = Literal["runpod", "gemini", "elevenlabs", "free"]


class SpendLine(BaseModel):
    provider: str
    kind: CostKind
    cost_usd: Decimal


class EngineStatus(BaseModel):
    """One engine the platform calls: whether it is set up (never its secrets) and the
    newest failure of its jobs in the last 7 days."""

    engine: str
    label: str
    is_configured: bool
    setting: str
    last_error: str | None
    last_error_at: datetime | None


class DiskRead(BaseModel):
    """M49 (A): the disk under the media storage (shared with other products on the
    server), its level against DISK_WARN_PERCENT / DISK_CRITICAL_PERCENT, and what of it
    Zoetale's own scratch space and database take."""

    total_bytes: int
    used_bytes: int
    free_bytes: int
    used_percent: float
    level: Literal["ok", "warning", "critical"]
    warn_percent: float
    critical_percent: float
    tmp_bytes: int
    database_bytes: int
    media_storage: Literal["local", "r2"]


class AdminOverview(BaseModel):
    users_total: int
    users_active_7_days: int
    renders_7_days: int
    renders_30_days: int
    spend_today: list[SpendLine]
    spend_today_usd: Decimal
    spend_month: list[SpendLine]
    spend_month_usd: Decimal
    jobs_queued: int
    jobs_running: int
    jobs_failed_24_hours: int
    waitlist_pending: int
    engines: list[EngineStatus]
    # M42: dollars per credit (CREDIT_COST_USD), so the panel shows credits beside dollars.
    credit_cost_usd: Decimal
    # M49 (A): the storage disk (a banner from 80 %, new file work refused from 90 %).
    disk: DiskRead


class KindSpend(BaseModel):
    kind: CostKind
    cost_usd: Decimal


class AdminUserRow(BaseModel):
    id: uuid.UUID
    email: str | None
    display_name: str
    role: UserRole
    status: UserStatus
    created_at: datetime
    last_login_at: datetime | None
    has_api_key: bool
    spend_month_usd: Decimal
    spend_total_usd: Decimal
    project_count: int
    series_count: int
    active_jobs: int
    # M38 D: the admin's per-user limits; null = the server's default.
    job_concurrency: int | None
    video_concurrency: int | None
    storage_quota_bytes: int | None
    storage_used_bytes: int | None = Field(description="Null until counted.")
    # M43: the plan, tags, and credits (monthly + lasting) in the list.
    plan_code: str = "free"
    tags: list[str] = Field(default_factory=list)
    credits: int = 0


class AdminUserList(BaseModel):
    users: list[AdminUserRow]
    total: int
    offset: int
    limit: int


class AdminUserDetail(AdminUserRow):
    spend_month_by_kind: list[KindSpend]
    spend_total_by_kind: list[KindSpend]
    session_count: int
    is_self: bool = Field(description="The signed-in admin (cannot disable or demote).")
    effective_job_concurrency: int
    effective_video_concurrency: int
    effective_storage_quota_bytes: int
    storage_reconciled_at: datetime | None
    storage_is_stale: bool


class AdminUserDelete(BaseModel):
    """M51 B: the user's email typed again, and why (kept in the audit log)."""

    confirm_email: str = Field(min_length=1, max_length=320)
    reason: str = Field(min_length=3, max_length=500)


class AdminUserUpdate(BaseModel):
    """Only the fields sent change; an explicit null limit goes back to the default."""

    status: Literal[UserStatus.active, UserStatus.disabled] | None = None
    role: UserRole | None = None
    job_concurrency: int | None = Field(default=None, ge=1, le=50)
    video_concurrency: int | None = Field(default=None, ge=1, le=50)
    storage_quota_bytes: int | None = Field(default=None, ge=0)


class AccessGrantRead(BaseModel):
    id: uuid.UUID
    email: str
    note: str
    invited_by_email: str | None
    created_at: datetime
    has_signed_in: bool


class AccessGrantCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN)
    note: str = Field(default="", max_length=300)


class WaitlistRead(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    wants: str
    company: str
    locale: str
    status: WaitlistStatus
    created_at: datetime
    has_access: bool
    # M43: where the visitor came from (utm_source, utm_medium, utm_campaign, referrer).
    source: dict[str, str] = Field(default_factory=dict)


class AdminJobRead(BaseModel):
    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    provider: JobProvider
    owner_id: uuid.UUID
    owner_email: str | None
    project_id: uuid.UUID | None
    project_title: str | None
    series_id: uuid.UUID | None
    error_message: str | None
    attempts: int
    wait_count: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    estimated_cost_usd: Decimal | None
    can_cancel: bool


class AdminJobList(BaseModel):
    jobs: list[AdminJobRead]


class AdminSceneRead(BaseModel):
    id: uuid.UUID
    position: int
    script_status: str
    image_status: str | None
    audio_status: str | None
    clip_status: str | None
    clip_provider: str | None


class AdminProjectRead(BaseModel):
    """Read-only: what an admin may see of a user's project (no editing of their work)."""

    id: uuid.UUID
    title: str
    format: ProjectFormat
    stage: ProjectStage
    owner_id: uuid.UUID
    owner_email: str | None
    series_id: uuid.UUID | None
    series_title: str | None
    created_at: datetime
    spend_usd: Decimal
    scenes: list[AdminSceneRead]
    render_status: str | None
    jobs: list[AdminJobRead]


class CostRow(BaseModel):
    id: uuid.UUID
    created_at: datetime
    owner_id: uuid.UUID
    owner_email: str | None
    project_id: uuid.UUID | None
    project_title: str | None
    job_id: uuid.UUID | None
    kind: CostKind
    provider: str
    model: str
    units: dict[str, Any]
    cost_usd: Decimal | None


class DailyCost(BaseModel):
    day: date
    cost_usd: Decimal


class CostList(BaseModel):
    rows: list[CostRow]
    total: int
    offset: int
    limit: int
    total_usd: Decimal
    daily: list[DailyCost]


class VideoCost(BaseModel):
    project_id: uuid.UUID
    title: str
    format: ProjectFormat
    stage: ProjectStage
    owner_email: str | None
    scene_count: int
    render_duration_ms: int | None
    cost_usd: Decimal
    by_kind: list[KindSpend]


class VideoCostList(BaseModel):
    videos: list[VideoCost]


class AuditEntryRead(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor_id: uuid.UUID | None
    actor_email: str | None
    action: str
    target_type: str
    target_id: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class AuditLog(BaseModel):
    entries: list[AuditEntryRead]
