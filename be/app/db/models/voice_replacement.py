import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import VoiceReplacementReason


class VoiceReplacement(IdMixin, OwnedMixin, TimestampMixin, Base):
    """A voice the app replaced by itself, kept until the user dismisses the notice: a
    replacement made outside a request (a migration) has no response to report it in."""

    __tablename__ = "voice_replacements"
    __table_args__ = (
        enum_check("reason", VoiceReplacementReason),
        CheckConstraint("num_nonnulls(series_id, project_id) = 1", name="one_owner"),
    )

    # A series (its narrator or a character) or a narration project (its narrator).
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Null for the narrator, or once the character is deleted (its name is kept).
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("characters.id", ondelete="SET NULL")
    )
    character_name: Mapped[str | None] = mapped_column(Text)
    previous_voice: Mapped[str] = mapped_column(Text)
    new_voice: Mapped[str] = mapped_column(Text)
    reason: Mapped[VoiceReplacementReason] = mapped_column(TextEnum(VoiceReplacementReason))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
