"""M43: what the admin panel controls and watches across the platform: feature flags,
engine kill switches, announcements, platform settings (maintenance, spend alerts), invite
codes, admins' notes on users, sign-in history, provider throttles, and the runner's
heartbeats. CLAUDE.md §5 "Admin panel" (M43)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import (
    AnnouncementAudience,
    AnnouncementLevel,
    EngineName,
    FeatureKey,
    SessionScope,
)


class FeatureFlag(IdMixin, TimestampMixin, Base):
    """One switch. A user override wins over a plan override, which wins over the global
    value (`services/features.py`). A key without a row has its default."""

    __tablename__ = "feature_flags"
    __table_args__ = (
        enum_check("key", FeatureKey),
        UniqueConstraint("key", name="uq_feature_flags_key"),
    )

    key: Mapped[FeatureKey] = mapped_column(TextEnum(FeatureKey))
    is_enabled: Mapped[bool] = mapped_column(Boolean)
    # {plan_code: bool}
    plan_overrides: Mapped[dict[str, bool]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    # {user_id: bool}
    user_overrides: Mapped[dict[str, bool]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )


class EngineSwitch(IdMixin, TimestampMixin, Base):
    """An engine an admin turned off (a row with `is_enabled = false` and the reason).
    Jobs of an engine that is off cannot be queued; queued ones wait."""

    __tablename__ = "engine_switches"
    __table_args__ = (
        enum_check("engine", EngineName),
        UniqueConstraint("engine", name="uq_engine_switches_engine"),
    )

    engine: Mapped[EngineName] = mapped_column(TextEnum(EngineName))
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Announcement(IdMixin, TimestampMixin, Base):
    __tablename__ = "announcements"
    __table_args__ = (
        enum_check("level", AnnouncementLevel),
        enum_check("audience", AnnouncementAudience),
    )

    level: Mapped[AnnouncementLevel] = mapped_column(TextEnum(AnnouncementLevel))
    # {"en", "az"}
    text: Mapped[dict[str, str]] = mapped_column(JSONB)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audience: Mapped[AnnouncementAudience] = mapped_column(
        TextEnum(AnnouncementAudience),
        default=AnnouncementAudience.all,
        server_default=AnnouncementAudience.all,
    )
    audience_value: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class PlatformSetting(TimestampMixin, Base):
    """A platform-wide value by key: `maintenance` (`{is_on, message: {en, az}}`) and
    `spend_alerts` (`{provider: usd | null}`)."""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB)


class InviteCode(IdMixin, TimestampMixin, Base):
    """A single-use code that lets one email in (it becomes an access grant)."""

    __tablename__ = "invite_codes"
    __table_args__ = (UniqueConstraint("code", name="uq_invite_codes_code"),)

    # Upper-case.
    code: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    used_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    used_email: Mapped[str | None] = mapped_column(Text)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdminUserNote(IdMixin, TimestampMixin, Base):
    __tablename__ = "admin_user_notes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)


class SignInEvent(IdMixin, TimestampMixin, Base):
    """A successful sign-in. No IP address: only the country the proxy reports."""

    __tablename__ = "sign_in_events"
    __table_args__ = (
        enum_check("scope", SessionScope),
        Index("ix_sign_in_events_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    scope: Mapped[SessionScope] = mapped_column(TextEnum(SessionScope))
    method: Mapped[str] = mapped_column(Text)
    user_agent: Mapped[str] = mapped_column(Text, default="", server_default="")
    country: Mapped[str | None] = mapped_column(Text)


class ProviderThrottle(IdMixin, TimestampMixin, Base):
    """A job put back in the queue because its provider answered 429 (M42 G4)."""

    __tablename__ = "provider_throttles"
    __table_args__ = (Index("ix_provider_throttles_created_at", "created_at"),)

    provider: Mapped[str] = mapped_column(Text)
    job_id: Mapped[uuid.UUID | None] = mapped_column()


class WorkerHeartbeat(TimestampMixin, Base):
    """The job runner's last sign of life, upserted every 15 s (`updated_at`)."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(Text, primary_key=True)
    hostname: Mapped[str] = mapped_column(Text, default="", server_default="")
    running_jobs: Mapped[int] = mapped_column(default=0, server_default="0")
