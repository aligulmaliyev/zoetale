import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import AmbienceProviderName, VideoOperationStatus


class AmbienceOperation(IdMixin, TimestampMixin, Base):
    """One paid generation of a clip's sound (M31): unique per `generate_ambience` job, so a
    job never starts two. Committed as `starting` before the provider is called; a
    `starting` row found later is never started again (as `video_operations`)."""

    __tablename__ = "ambience_operations"
    __table_args__ = (
        enum_check("status", VideoOperationStatus),
        enum_check("provider", AmbienceProviderName),
    )

    clip_asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("video_clip_assets.id", ondelete="CASCADE"), index=True
    )
    # The generate_ambience job that started it; no FK: the row outlives the job.
    job_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    status: Mapped[VideoOperationStatus] = mapped_column(
        TextEnum(VideoOperationStatus),
        default=VideoOperationStatus.starting,
        server_default=VideoOperationStatus.starting,
    )
    provider: Mapped[AmbienceProviderName] = mapped_column(TextEnum(AmbienceProviderName))
    model: Mapped[str] = mapped_column(Text)
    # The provider's operation ID; null only while `starting`.
    operation_name: Mapped[str | None] = mapped_column(Text, unique=True)
    # What the sound was asked to be (the scene's ambience prompt; may be empty).
    prompt_snapshot: Mapped[str] = mapped_column(Text, default="", server_default="")
    # The clip length it was made for.
    duration_ms: Mapped[int] = mapped_column(Integer)
    # The stored sound (AAC), relative to STORAGE_ROOT; null until downloaded.
    file_path: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
