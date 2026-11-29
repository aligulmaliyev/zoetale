import uuid

from sqlalchemy import ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class AccessGrant(IdMixin, TimestampMixin, Base):
    """M38: an email that may sign in during the closed beta (added by an admin, or by
    approving a waitlist request). `ALLOWED_EMAILS` stays a bootstrap fallback. Removing a
    grant blocks later sign-ins; it neither ends sessions nor disables the account."""

    __tablename__ = "access_grants"
    __table_args__ = (UniqueConstraint("email", name="uq_access_grants_email"),)

    # Stored lower-case.
    email: Mapped[str] = mapped_column(Text)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
