"""M47: credit gifts (CLAUDE.md §5 "Open sign-up and gifts").

A gift gives a fixed number of lasting credits once per user and once per Google account:
offered to the first `max_claims` users who accept it (`first_n`), or redeemed with a code
(`code`). Gifts are paused, never deleted, so their claims always have one.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import GiftKind


class CreditGift(IdMixin, TimestampMixin, Base):
    __tablename__ = "credit_gifts"
    __table_args__ = (
        enum_check("kind", GiftKind),
        UniqueConstraint("code", name="uq_credit_gifts_code"),
        CheckConstraint("(kind = 'code') = (code IS NOT NULL)", name="code_matches_kind"),
        CheckConstraint("kind <> 'first_n' OR max_claims IS NOT NULL", name="first_n_has_max"),
        CheckConstraint("credits > 0", name="credits_positive"),
        CheckConstraint("max_claims IS NULL OR max_claims > 0", name="max_claims_positive"),
        CheckConstraint("claims_count >= 0", name="claims_count_not_negative"),
    )

    # {"en", "az"}
    name: Mapped[dict[str, str]] = mapped_column(JSONB)
    credits: Mapped[int] = mapped_column(Integer)
    kind: Mapped[GiftKind] = mapped_column(TextEnum(GiftKind))
    max_claims: Mapped[int | None] = mapped_column(Integer)
    # Upper-case; only for `code` gifts.
    code: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    claims_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    # M51 A: a `first_n` gift also goes, by itself, to the earliest users who signed up
    # before it went live (`gifts.grant_gift_to_early_users`).
    is_auto_grant_existing: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    # M51: the last time it was turned on, and the first moment it was live (never moved
    # afterwards): users who signed up before `live_since` are its "early users".
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CreditGiftClaim(IdMixin, TimestampMixin, Base):
    """One user's claim of a gift. Kept when the account is deleted (`user_id` null, the
    Google account and email stay), so a new account of the same person cannot claim it
    again."""

    __tablename__ = "credit_gift_claims"
    __table_args__ = (
        UniqueConstraint("gift_id", "user_id", name="uq_credit_gift_claims_gift_id"),
        Index(
            "uq_credit_gift_claims_gift_id_google_sub",
            "gift_id",
            "google_sub",
            unique=True,
            postgresql_where="google_sub IS NOT NULL",
        ),
    )

    gift_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("credit_gifts.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    google_sub: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # M51 A: given by the early-user grant, not accepted or redeemed by the user.
    is_automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
