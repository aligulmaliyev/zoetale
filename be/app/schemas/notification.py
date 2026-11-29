"""M51 C: in-app notifications (`plans/milestones/M51/M51-decisions.md` D18 to D25)."""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.db.enums import (
    NotificationAudience,
    NotificationEvent,
    NotificationKind,
    NotificationLevel,
)


class NotificationItem(BaseModel):
    """A notification as the studio shows it. A system notification has no title or body:
    the studio writes them from `event` and `data`."""

    id: uuid.UUID
    kind: NotificationKind
    level: NotificationLevel
    title: dict[str, str]
    body: dict[str, str]
    link: str | None
    link_label: dict[str, str]
    event: NotificationEvent | None
    data: dict[str, Any]
    is_popup: bool
    starts_at: datetime
    seen_at: datetime | None
    read_at: datetime | None


class NotificationsRead(BaseModel):
    items: list[NotificationItem] = Field(description="The newest 50, newest first.")
    unread_count: int
    popup: NotificationItem | None = Field(
        description="The oldest live pop-up this user has not been shown yet."
    )


class LocalizedText(BaseModel):
    en: str = Field(min_length=1, max_length=1000)
    az: str = Field(min_length=1, max_length=1000)


class LocalizedTitle(BaseModel):
    en: str = Field(min_length=1, max_length=120)
    az: str = Field(min_length=1, max_length=120)


class LocalizedLabel(BaseModel):
    en: str = Field(min_length=1, max_length=40)
    az: str = Field(min_length=1, max_length=40)


class NotificationCreate(BaseModel):
    """An announcement. `audience` `plan` takes the plan's code in `audience_value`, `user`
    the user's id in `user_id`. A link is a studio path (`/app/...`) or an https URL."""

    title: LocalizedTitle
    body: LocalizedText
    link: str | None = Field(default=None, max_length=500, pattern=r"^(/app(/\S*)?|https://\S+)$")
    link_label: LocalizedLabel | None = None
    level: NotificationLevel = NotificationLevel.info
    audience: NotificationAudience = NotificationAudience.all
    audience_value: str | None = Field(default=None, max_length=64)
    user_id: uuid.UUID | None = None
    is_popup: bool = False
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.link is None) != (self.link_label is None):
            raise ValueError("A link needs its button text, and a button text needs a link.")
        if (self.audience is NotificationAudience.plan) != (self.audience_value is not None):
            raise ValueError("A plan audience needs the plan, and only a plan audience has one.")
        if (self.audience is NotificationAudience.user) != (self.user_id is not None):
            raise ValueError("A one-user audience needs the user, and only it has one.")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("The notification must end after it starts.")
        return self


class AdminNotificationRead(BaseModel):
    id: uuid.UUID
    title: dict[str, str]
    body: dict[str, str]
    link: str | None
    link_label: dict[str, str]
    level: NotificationLevel
    audience: NotificationAudience
    audience_value: str | None
    user_id: uuid.UUID | None
    user_email: str | None
    is_popup: bool
    starts_at: datetime
    ends_at: datetime | None
    created_by_email: str | None
    created_at: datetime
    seen_count: int
    read_count: int
    status: Literal["scheduled", "live", "ended"]
