"""M43: what the studio reads about the platform: features switched off for the user,
engines paused, maintenance, and live announcements."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.db.enums import AnnouncementLevel, EngineName, FeatureKey


class FeaturesRead(BaseModel):
    disabled: list[FeatureKey]


class PausedEngineRead(BaseModel):
    engine: EngineName
    reason: str


class MaintenanceRead(BaseModel):
    is_on: bool
    message: dict[str, str]


class AnnouncementRead(BaseModel):
    id: uuid.UUID
    level: AnnouncementLevel
    text: dict[str, str]
    starts_at: datetime
    ends_at: datetime | None


class PlatformStatusRead(BaseModel):
    maintenance: MaintenanceRead
    paused_engines: list[PausedEngineRead]
    announcements: list[AnnouncementRead]
