"""M50: product emails (`plans/milestones/M50/M50-decisions.md`)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.db.enums import EmailCategory, EmailKind, EmailStatus


class EmailPreferencesRead(BaseModel):
    is_studio_email_enabled: bool = Field(
        description="Videos and exports ready, clips paused, credits returned."
    )
    is_credits_email_enabled: bool = Field(description="Credits added, a low balance.")


class EmailPreferencesUpdate(BaseModel):
    is_studio_email_enabled: bool | None = None
    is_credits_email_enabled: bool | None = None


class EmailUnsubscribeRead(BaseModel):
    """What an unsubscribe link turns off, and whether it is still on."""

    category: EmailCategory
    is_enabled: bool


class ResendWebhookAck(BaseModel):
    result: str


class EmailTemplateRead(BaseModel):
    kind: EmailKind
    category: EmailCategory
    pill: str
    sender: str
    can_turn_off: bool = Field(description="Its readers can turn it off (Studio, Credits).")


class EmailPreviewRead(EmailTemplateRead):
    subject: str
    preheader: str
    html: str
    text: str


class EmailTestQueued(BaseModel):
    id: uuid.UUID
    to_address: str = Field(description="Masked.")
    is_email_enabled: bool = Field(
        description="EMAIL_ENABLED: off, the test is logged as skipped, nothing is sent."
    )
    provider: str


class EmailLogEntryRead(BaseModel):
    id: uuid.UUID
    kind: EmailKind
    category: EmailCategory
    status: EmailStatus
    to_address: str = Field(description="Masked.")
    user_id: uuid.UUID | None
    subject: str | None
    error: str | None
    attempts: int
    is_test: bool
    created_at: datetime
    send_after: datetime
    sent_at: datetime | None


class EmailLogPageRead(BaseModel):
    items: list[EmailLogEntryRead]
    total: int
    page: int
    page_size: int
    is_email_enabled: bool
    provider: str
