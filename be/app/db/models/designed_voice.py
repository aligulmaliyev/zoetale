import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import DesignedVoiceStatus


class DesignedVoice(IdMixin, OwnedMixin, TimestampMixin, Base):
    """A voice the app created with Voice Design (stored on Google). Rows are never
    deleted, so the app always knows which Google voices are its own; only these are ever
    deleted on Google."""

    __tablename__ = "designed_voices"
    __table_args__ = (
        enum_check("status", DesignedVoiceStatus),
        # The deletion sweep: released voices not deleted yet.
        Index("ix_designed_voices_status_released_at", "status", "released_at"),
    )

    voice_id: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[DesignedVoiceStatus] = mapped_column(
        TextEnum(DesignedVoiceStatus),
        default=DesignedVoiceStatus.candidate,
        server_default=DesignedVoiceStatus.candidate,
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    # The character it was designed for (candidates are listed per character).
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("characters.id", ondelete="SET NULL"), index=True
    )
    prompt: Mapped[str] = mapped_column(Text)
    # The design_voice job that created it: a rerun after a crash reuses this row instead
    # of creating a second voice on Google. No FK: the row outlives the job.
    job_id: Mapped[uuid.UUID | None] = mapped_column(unique=True)
    # The user's key that created it (M22): the voice lives in that key's Google project and
    # is deleted with it. Null for voices made with the server's development key.
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_api_keys.id", ondelete="SET NULL"), index=True
    )
    # The spoken sample (MP3), relative to STORAGE_ROOT; null until it is saved.
    sample_path: Mapped[str | None] = mapped_column(Text)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delete_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_delete_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
