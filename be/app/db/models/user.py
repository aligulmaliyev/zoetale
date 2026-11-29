import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import AcknowledgementKind, SessionScope, UserRole, UserStatus


class User(IdMixin, TimestampMixin, Base):
    """Someone who signs in with Google (CLAUDE.md §5 "Accounts and ownership").

    M42: the plan its subscription gives (`plan_id`, kept in sync by every subscription
    transition; null = Free) and its cached credit balances (the ledger, `credit_entries`,
    is the truth; both change only together, under `FOR UPDATE`).
    """

    __tablename__ = "users"
    __table_args__ = (
        enum_check("role", UserRole),
        enum_check("status", UserStatus),
        # Emails are stored lower-case, so this compares them ignoring case.
        UniqueConstraint("email", name="uq_users_email"),
        Index("ix_users_signup_ip_hash_created_at", "signup_ip_hash", "created_at"),
    )

    # Google's stable subject id; null until the user signs in with Google (the first admin
    # created by a migration is claimed at their first sign-in).
    google_sub: Mapped[str | None] = mapped_column(Text, unique=True)
    email: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    avatar_url: Mapped[str | None] = mapped_column(Text)
    role: Mapped[UserRole] = mapped_column(
        TextEnum(UserRole), default=UserRole.user, server_default=UserRole.user
    )
    status: Mapped[UserStatus] = mapped_column(
        TextEnum(UserStatus), default=UserStatus.active, server_default=UserStatus.active
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M38: an admin's per-user limits; null = the server's defaults (`entitlements`).
    job_concurrency: Mapped[int | None] = mapped_column(Integer)
    video_concurrency: Mapped[int | None] = mapped_column(Integer)
    storage_quota_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # M42: plans and credits.
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    credits_monthly: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    credits_lasting: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # M43: an admin's tags (lower-case, at most 10) and the overrides of the entitlement keys
    # the three M38 columns do not hold (`{key: value}`, checked by `parse_entitlement`).
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    entitlement_overrides: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    # M40: the admin panel's sign-in. The password as an scrypt hash (`security/passwords`),
    # failed attempts and the lockout they cause, and the authenticator (TOTP) secret sealed
    # with the envelope encryption, bound to the user (`security/envelope`). `totp_enabled_at`
    # is null while a secret is only set up, not confirmed; `totp_last_step` is the last
    # accepted time step, so a code is accepted once.
    password_hash: Mapped[str | None] = mapped_column(Text)
    password_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    totp_secret_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_wrapped_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_master_key_id: Mapped[str | None] = mapped_column(Text)
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # M47: the client address the account was made from, as a keyed hash (never the
    # address), for the sign-up limit per network.
    signup_ip_hash: Mapped[str | None] = mapped_column(Text)
    # M50: the two kinds of email a user can turn off (the Account page, or an email's
    # unsubscribe link).
    is_studio_email_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    is_credits_email_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    # M51 B: set when an admin deleted the account (its email then says so).
    closed_by_admin_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    acknowledgements: Mapped[list["UserAcknowledgement"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    def has_acknowledged(self, kind: AcknowledgementKind, version: str) -> bool:
        return any(item.kind is kind and item.version == version for item in self.acknowledgements)


class UserSession(IdMixin, TimestampMixin, Base):
    """A signed-in browser. The cookie holds a random token; only its hash is stored, so a
    database leak does not reveal usable sessions. The CSRF token is bound to the session
    the same way."""

    __tablename__ = "sessions"
    __table_args__ = (enum_check("scope", SessionScope),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    csrf_token_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(Text, default="", server_default="")
    # M38: the app (`app`) or the admin panel (`admin`) it was created on; it works only there.
    scope: Mapped[SessionScope] = mapped_column(
        TextEnum(SessionScope), default=SessionScope.app, server_default=SessionScope.app
    )

    user: Mapped["User"] = relationship(lazy="selectin")


class UserAcknowledgement(IdMixin, TimestampMixin, Base):
    """A versioned confirmation a user gave (e.g. 18 or older)."""

    __tablename__ = "user_acknowledgements"
    __table_args__ = (
        enum_check("kind", AcknowledgementKind),
        UniqueConstraint(
            "user_id", "kind", "version", name="uq_user_acknowledgements_user_id_kind_version"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[AcknowledgementKind] = mapped_column(TextEnum(AcknowledgementKind))
    version: Mapped[str] = mapped_column(Text)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="acknowledgements")
