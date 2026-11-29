import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import VideoOperationStatus


class VideoOperation(IdMixin, TimestampMixin, Base):
    """One paid video generation: a segment of a clip version. Unique per clip version and
    segment, so a segment is never generated twice. The row is committed as `starting`
    before the provider is called; a `starting` row found later is never started again."""

    __tablename__ = "video_operations"
    __table_args__ = (
        UniqueConstraint(
            "clip_asset_id", "segment_index", name="uq_video_operations_clip_asset_id_segment"
        ),
        enum_check("status", VideoOperationStatus),
        # The concurrency check: operations starting or running now.
        Index("ix_video_operations_status", "status"),
    )

    clip_asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("video_clip_assets.id", ondelete="CASCADE")
    )
    segment_index: Mapped[int] = mapped_column(Integer)
    # The generate_clip job that started it; no FK: the row outlives the job.
    job_id: Mapped[uuid.UUID]
    # The user's key that started it (M22): it is polled and downloaded with that key.
    # Null for operations started with the server's development key (or a placeholder).
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_api_keys.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[VideoOperationStatus] = mapped_column(
        TextEnum(VideoOperationStatus),
        default=VideoOperationStatus.starting,
        server_default=VideoOperationStatus.starting,
    )
    # The provider's operation ID; null while `starting`, and for a segment reused from an
    # earlier version of the clip ("Continue": already generated and paid).
    operation_name: Mapped[str | None] = mapped_column(Text, unique=True)
    duration_seconds: Mapped[int] = mapped_column(Integer)
    # The downloaded segment, relative to STORAGE_ROOT.
    file_path: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set with `succeeded` / `failed`; set while still `running`, the generation finished
    # and was costed, and only its download is missing (retried on later polls).
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    # M36: RunPod's own state while pending (`IN_QUEUE` / `IN_PROGRESS`) and how long it has
    # run, from the last poll: the queue's ETA.
    provider_status: Mapped[str | None] = mapped_column(Text)
    execution_ms: Mapped[int | None] = mapped_column(Integer)
