import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class UserStorageUsage(TimestampMixin, Base):
    """M38 (M23): the bytes a user's files take. Uploads add their size under this row's
    lock; a job that wrote files marks it stale and the storage sweeper counts the files
    again (`services/storage_usage.py`)."""

    __tablename__ = "user_storage_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    is_stale: Mapped[bool] = mapped_column(default=True, server_default="true")
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
