import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.character import Character


class CharacterPhoto(IdMixin, TimestampMixin, Base):
    """M29: a photo the user uploaded of a character (a person, a pet, a toy, a drawing).

    Stored only after its metadata was stripped (`media/image_metadata.py`); a JPEG keeps
    its EXIF orientation, also recorded here so jobs can make it upright. Not versioned."""

    __tablename__ = "character_photos"
    __table_args__ = (
        UniqueConstraint(
            "character_id",
            "position",
            name="uq_character_photos_character_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    character_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("characters.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    file_path: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)
    orientation: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # M52: when the user confirmed that every person in it agreed to the use of their
    # likeness (`LIKENESS_CONSENT_TEXT`); photos from before M52 have their upload's time
    # (M29's required confirmation).
    likeness_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    character: Mapped["Character"] = relationship(back_populates="photos")
