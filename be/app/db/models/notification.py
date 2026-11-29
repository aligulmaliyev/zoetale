"""M51 C: in-app notifications (CLAUDE.md §5 "Notifications").

A notification is an admin's announcement (to everyone, a plan, or one user) or a system
notification about one user's work, written in the same moments as the M50 emails. A
system notification stores its event and numbers; the studio writes its text (en, az). Each
user's progress with one (seen, pop-up shown, read) is a `notification_states` row.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import (
    NotificationAudience,
    NotificationEvent,
    NotificationKind,
    NotificationLevel,
)


class Notification(IdMixin, TimestampMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        enum_check("kind", NotificationKind),
        enum_check("audience", NotificationAudience),
        enum_check("level", NotificationLevel),
        enum_check("event", NotificationEvent),
        UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
        CheckConstraint(
            "(audience = 'user') = (user_id IS NOT NULL)", name="user_audience_has_user"
        ),
        CheckConstraint(
            "(audience = 'plan') = (audience_value IS NOT NULL)", name="plan_audience_has_plan"
        ),
        CheckConstraint("(kind = 'system') = (event IS NOT NULL)", name="system_has_event"),
        CheckConstraint("kind <> 'system' OR audience = 'user'", name="system_is_personal"),
        Index("ix_notifications_starts_at", "starts_at"),
    )

    kind: Mapped[NotificationKind] = mapped_column(TextEnum(NotificationKind))
    audience: Mapped[NotificationAudience] = mapped_column(TextEnum(NotificationAudience))
    # The plan's code for `audience = plan`.
    audience_value: Mapped[str | None] = mapped_column(Text)
    # The one user for `audience = user`; the notification goes with them.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # {"en", "az"}; empty for a system notification (the studio writes its text).
    title: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    body: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    # A studio path ("/app/...") or an https URL, and its button {"en", "az"}.
    link: Mapped[str | None] = mapped_column(Text)
    link_label: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    level: Mapped[NotificationLevel] = mapped_column(
        TextEnum(NotificationLevel), default=NotificationLevel.info, server_default="info"
    )
    is_popup: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # System notifications: what happened, its numbers and ids, and one row per moment.
    event: Mapped[NotificationEvent | None] = mapped_column(TextEnum(NotificationEvent))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    dedupe_key: Mapped[str | None] = mapped_column(Text)


class NotificationState(IdMixin, TimestampMixin, Base):
    """One user's progress with one notification (no row: not seen yet)."""

    __tablename__ = "notification_states"
    __table_args__ = (
        UniqueConstraint(
            "notification_id", "user_id", name="uq_notification_states_notification_id"
        ),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    popup_shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
