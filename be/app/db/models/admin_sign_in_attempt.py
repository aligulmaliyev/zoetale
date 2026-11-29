from sqlalchemy import Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class AdminSignInAttempt(IdMixin, TimestampMixin, Base):
    """M40: one attempt to sign in to the admin panel (password or code step), counted per
    client address (a keyed hash, never the address) for the per-address limit. Rows older
    than the limit's window are deleted as new attempts arrive."""

    __tablename__ = "admin_sign_in_attempts"
    __table_args__ = (
        Index("ix_admin_sign_in_attempts_ip_hash_created_at", "ip_hash", "created_at"),
    )

    ip_hash: Mapped[str] = mapped_column(Text)
