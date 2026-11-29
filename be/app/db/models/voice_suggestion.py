import uuid

from sqlalchemy import ForeignKey, Index, SmallInteger, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import VoiceSuggestionStatus


class VoiceSuggestion(IdMixin, TimestampMixin, Base):
    """A prebuilt voice suggested for a character, with the in-character sample it spoke.
    Not versioned; a discarded suggestion's sample file is deleted."""

    __tablename__ = "voice_suggestions"
    __table_args__ = (
        enum_check("status", VoiceSuggestionStatus),
        Index("ix_voice_suggestions_character_id_status", "character_id", "status"),
    )

    character_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"))
    # The suggest_voices job that made it; no FK: the row outlives the job.
    job_id: Mapped[uuid.UUID]
    voice_name: Mapped[str] = mapped_column(Text)
    # 1 is the best match.
    rank: Mapped[int] = mapped_column(SmallInteger)
    reason: Mapped[str] = mapped_column(Text)
    sample_text: Mapped[str] = mapped_column(Text)
    # The spoken sample (MP3), relative to STORAGE_ROOT.
    sample_path: Mapped[str] = mapped_column(Text)
    status: Mapped[VoiceSuggestionStatus] = mapped_column(
        TextEnum(VoiceSuggestionStatus),
        default=VoiceSuggestionStatus.open,
        server_default=VoiceSuggestionStatus.open,
    )
