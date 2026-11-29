import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import ContentStatus, MusicRole, MusicSource

if TYPE_CHECKING:
    from app.db.models.project import Project
    from app.db.models.series import Series


class MusicTrack(IdMixin, TimestampMixin, Base):
    """A track of a music library (CLAUDE.md §5 "Sound: ambience and music"): a series'
    (for its episodes) or a narration project's own. An upload whose rights the user
    confirmed, or a generated instrumental. Not versioned: a new generation or upload is a
    new track."""

    __tablename__ = "music_tracks"
    __table_args__ = (
        enum_check("role", MusicRole),
        enum_check("source", MusicSource),
        enum_check("status", ContentStatus),
        CheckConstraint("(series_id IS NULL) <> (project_id IS NULL)", name="one_owner"),
    )

    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    # A narration project's own library (episodes use their series').
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[MusicRole] = mapped_column(TextEnum(MusicRole))
    title: Mapped[str] = mapped_column(Text)
    source: Mapped[MusicSource] = mapped_column(TextEnum(MusicSource))
    status: Mapped[ContentStatus] = mapped_column(
        TextEnum(ContentStatus), default=ContentStatus.draft, server_default=ContentStatus.draft
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    # Detected from the content (uploads) or given by the provider (generated).
    mime_type: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    # Generated tracks: the full prompt sent and the model.
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    # Uploads: when the user confirmed they hold the rights to it (required).
    rights_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)

    series: Mapped["Series | None"] = relationship(
        back_populates="music_tracks", foreign_keys=[series_id]
    )
    project: Mapped["Project | None"] = relationship(
        back_populates="music_tracks", foreign_keys=[project_id]
    )
