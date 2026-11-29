"""M50: product emails (CLAUDE.md §5 "Emails").

`email_messages` is the email queue and its log: one row per email, created in the same
transaction as the moment it tells about, with a unique `dedupe_key`, so "once" holds even
when two workers race. `EmailWorker` sends due rows (`send_after`); whether one is sent at
all is decided then (email off, the category off, a suppressed address). The row keeps
ids, never the email's text; for the team's mail (no user) it keeps the numbers it shows.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import EmailCategory, EmailKind, EmailStatus, SuppressionReason


class EmailMessage(IdMixin, TimestampMixin, Base):
    __tablename__ = "email_messages"
    __table_args__ = (
        enum_check("kind", EmailKind),
        enum_check("category", EmailCategory),
        enum_check("status", EmailStatus),
        UniqueConstraint("dedupe_key", name="uq_email_messages_dedupe_key"),
        Index("ix_email_messages_status_send_after", "status", "send_after"),
    )

    # Null for the team's mail, and once the user is removed (the log stays).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[EmailKind] = mapped_column(TextEnum(EmailKind))
    category: Mapped[EmailCategory] = mapped_column(TextEnum(EmailCategory))
    # Lower case; masked once an account-deletion email is sent or the account is removed.
    to_address: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(Text)
    status: Mapped[EmailStatus] = mapped_column(
        TextEnum(EmailStatus), default=EmailStatus.queued, server_default="queued"
    )
    # Ids for a user's mail (read again when sending); the numbers for the team's mail.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    send_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subject: Mapped[str] = mapped_column(Text, default="", server_default="")
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    # Why it failed or was skipped (redacted, the address masked).
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailSuppression(IdMixin, TimestampMixin, Base):
    """An address Resend told us bounced for good or complained (its webhook)."""

    __tablename__ = "email_suppressions"
    __table_args__ = (
        enum_check("reason", SuppressionReason),
        UniqueConstraint("address", name="uq_email_suppressions_address"),
    )

    # Lower case.
    address: Mapped[str] = mapped_column(Text)
    reason: Mapped[SuppressionReason] = mapped_column(TextEnum(SuppressionReason))
    # The webhook event (svix-id) that added it.
    event_id: Mapped[str] = mapped_column(Text, default="", server_default="")
