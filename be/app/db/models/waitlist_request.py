from typing import Any

from sqlalchemy import Index, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import WaitlistStatus


class WaitlistRequest(IdMixin, TimestampMixin, Base):
    """M38: someone asked for access from the landing page (closed beta). Not owned by a
    user: it comes before any account. Shown to admins, who approve it (an access grant)
    or dismiss it. `ip_hash` is a keyed hash of the client address, kept only to limit how
    many requests one address sends."""

    __tablename__ = "waitlist_requests"
    __table_args__ = (
        enum_check("status", WaitlistStatus),
        Index("ix_waitlist_requests_ip_hash_created_at", "ip_hash", "created_at"),
    )

    name: Mapped[str] = mapped_column(Text)
    # Stored lower-case.
    email: Mapped[str] = mapped_column(Text, index=True)
    wants: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text, default="", server_default="")
    locale: Mapped[str] = mapped_column(Text, default="en", server_default="en")
    status: Mapped[WaitlistStatus] = mapped_column(
        TextEnum(WaitlistStatus),
        default=WaitlistStatus.pending,
        server_default=WaitlistStatus.pending,
    )
    ip_hash: Mapped[str] = mapped_column(Text)
    # M43: where the request came from (`utm_source`, `utm_medium`, `utm_campaign`,
    # `referrer`).
    source: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
