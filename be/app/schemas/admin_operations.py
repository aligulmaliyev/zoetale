"""M43 B to E: the admin panel's users, product control, and operations
(`plans/milestones/M43/M43-decisions.md`)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.enums import (
    AnnouncementAudience,
    AnnouncementLevel,
    EngineName,
    FeatureKey,
    JobStatus,
    JobType,
    ProjectFormat,
    ProjectStage,
    SessionScope,
)
from app.schemas.admin import DiskRead, EngineStatus
from app.schemas.admin_business import AdminSubscriptionRow

TAG_PATTERN = r"^[a-z0-9-]{1,24}$"

# --- Users -----------------------------------------------------------------------------------


class SignInRead(BaseModel):
    scope: SessionScope
    method: str
    user_agent: str
    country: str | None
    created_at: datetime


class UserNoteRead(BaseModel):
    id: uuid.UUID
    body: str
    author_email: str | None
    created_at: datetime


class EntitlementRow(BaseModel):
    key: str
    override: Any = Field(description="The admin's value, or null (the plan decides).")
    effective: Any


class AdminUserProfile(BaseModel):
    """B1: what the user detail shows beyond M38's."""

    plan_code: str
    subscription: AdminSubscriptionRow | None
    credits_monthly: int
    credits_lasting: int
    credits_held: int
    is_unlimited: bool
    revenue_usd: Decimal
    cost_usd: Decimal
    margin_usd: Decimal
    render_count: int
    last_activity_at: datetime | None
    sign_ins: list[SignInRead]
    notes: list[UserNoteRead]
    tags: list[str]
    entitlements: list[EntitlementRow]


class UserNoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class UserTagsUpdate(BaseModel):
    tags: list[str] = Field(max_length=10)


class EntitlementsUpdate(BaseModel):
    """Every key at once; null clears an override."""

    values: dict[str, Any]


class WorkItem(BaseModel):
    id: uuid.UUID
    kind: Literal["project", "episode", "series"]
    title: str
    format: ProjectFormat | None
    stage: ProjectStage | None
    series_id: uuid.UUID | None
    updated_at: datetime


class UserWork(BaseModel):
    items: list[WorkItem]


class FlagUser(BaseModel):
    note: str = Field(default="", max_length=2000)
    disable: bool = False


# --- Feature flags, engines, announcements, maintenance -------------------------------------


class UserOverrideRead(BaseModel):
    user_id: uuid.UUID
    email: str | None
    is_enabled: bool


class FeatureFlagRead(BaseModel):
    key: FeatureKey
    is_enabled: bool
    is_default: bool
    plan_overrides: dict[str, bool]
    user_overrides: list[UserOverrideRead]


class UserOverrideWrite(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    is_enabled: bool


class FeatureFlagUpdate(BaseModel):
    is_enabled: bool
    plan_overrides: dict[str, bool] = Field(default_factory=dict)
    user_overrides: list[UserOverrideWrite] = Field(default_factory=list, max_length=200)


class EngineSwitchRead(BaseModel):
    engine: EngineName
    is_enabled: bool
    reason: str
    changed_by_email: str | None
    changed_at: datetime | None
    queued_jobs: int
    running_jobs: int


class EngineSwitchUpdate(BaseModel):
    is_enabled: bool
    reason: str = Field(default="", max_length=200)


class LocalizedMessage(BaseModel):
    en: str = Field(min_length=1, max_length=500)
    az: str = Field(min_length=1, max_length=500)


class AnnouncementAdminRead(BaseModel):
    id: uuid.UUID
    level: AnnouncementLevel
    text: dict[str, str]
    starts_at: datetime
    ends_at: datetime | None
    audience: AnnouncementAudience
    audience_value: str
    is_active: bool
    is_live: bool
    created_at: datetime


class AnnouncementWrite(BaseModel):
    level: AnnouncementLevel
    text: LocalizedMessage
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    audience: AnnouncementAudience = AnnouncementAudience.all
    audience_value: str = Field(default="", max_length=40)
    is_active: bool = True


class MaintenanceAdminRead(BaseModel):
    is_on: bool
    message: dict[str, str]


class MaintenanceWrite(BaseModel):
    is_on: bool
    message: dict[str, str] = Field(default_factory=dict)


class SpendAlerts(BaseModel):
    """USD per day per provider group; null = no alert."""

    gemini: Decimal | None = Field(default=None, ge=0)
    elevenlabs: Decimal | None = Field(default=None, ge=0)
    runpod: Decimal | None = Field(default=None, ge=0)


# --- Invites and the waitlist ---------------------------------------------------------------


class InviteRead(BaseModel):
    id: uuid.UUID
    code: str
    note: str
    expires_at: datetime | None
    created_by_email: str | None
    used_email: str | None
    used_at: datetime | None
    created_at: datetime


class InviteCreate(BaseModel):
    count: int = Field(default=1, ge=1, le=50)
    expires_at: datetime | None = None
    note: str = Field(default="", max_length=300)


class ApproveOldest(BaseModel):
    count: int = Field(ge=1, le=100)


class ApproveOldestResult(BaseModel):
    approved: int


# --- Providers and health -------------------------------------------------------------------


class ProviderRead(BaseModel):
    provider: EngineName
    spend_today_usd: Decimal
    spend_month_usd: Decimal
    requests_today: int
    requests_month: int
    throttled_today: int
    running_jobs: int
    cap: int
    is_enabled: bool
    alert_usd: Decimal | None
    is_over_alert: bool


class ProvidersRead(BaseModel):
    providers: list[ProviderRead]


class QueueDepth(BaseModel):
    job_type: JobType
    queued: int
    running: int


class WorkerRead(BaseModel):
    worker_id: str
    hostname: str
    running_jobs: int
    last_seen_at: datetime
    is_stale: bool


class HourBucket(BaseModel):
    hour: datetime
    succeeded: int
    failed: int


class SlowJob(BaseModel):
    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    seconds: float
    owner_email: str | None


class ErrorCount(BaseModel):
    code: str
    status: int
    count: int
    request_ids: list[str]
    last_at: datetime


class FailureCount(BaseModel):
    job_type: JobType
    count: int


class StorageUser(BaseModel):
    user_id: uuid.UUID
    email: str | None
    bytes: int


class OpsHealthRead(BaseModel):
    queue: list[QueueDepth]
    jobs_queued: int
    jobs_running: int
    workers: list[WorkerRead]
    hours: list[HourBucket]
    failure_rate: float
    slowest: list[SlowJob]
    errors: list[ErrorCount]
    failures_by_type: list[FailureCount]
    storage_total_bytes: int
    storage_top: list[StorageUser]
    runpod_objects: int | None
    engines: list[EngineStatus]
    database_bytes: int
    # M49 (A): the storage disk, `tmp/`, and the database together.
    disk: DiskRead
    checked_at: datetime


# --- Analytics ------------------------------------------------------------------------------


class DayCount(BaseModel):
    day: str
    count: int


class WeekCount(BaseModel):
    week: str
    count: int


class FunnelStep(BaseModel):
    step: Literal["signed_up", "first_work", "first_script", "first_image", "first_render"]
    users: int


class LabelCount(BaseModel):
    label: str
    count: int


class AnalyticsRead(BaseModel):
    signups: list[DayCount]
    funnel: list[FunnelStep]
    weekly_active: list[WeekCount]
    renders: list[DayCount]
    cost_per_video_usd: Decimal | None
    languages: list[LabelCount]
    formats: list[LabelCount]


# --- Content and search ---------------------------------------------------------------------


class ContentItem(BaseModel):
    kind: Literal["image", "render"]
    asset_id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    owner_id: uuid.UUID
    owner_email: str | None
    owner_tags: list[str]
    created_at: datetime


class ContentRead(BaseModel):
    images: list[ContentItem]
    renders: list[ContentItem]


class SearchHit(BaseModel):
    kind: Literal["user", "project", "series", "transaction"]
    id: uuid.UUID
    title: str
    subtitle: str
    user_id: uuid.UUID | None


class SearchRead(BaseModel):
    hits: list[SearchHit]
