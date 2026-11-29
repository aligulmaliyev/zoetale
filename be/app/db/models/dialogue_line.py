import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.asset import LineAudioAsset
    from app.db.models.character import Character
    from app.db.models.scene import Scene


class DialogueLine(IdMixin, TimestampMixin, Base):
    """One spoken line of a cartoon scene; `character_id` NULL means the narrator."""

    __tablename__ = "dialogue_lines"
    __table_args__ = (
        UniqueConstraint(
            "scene_id",
            "position",
            name="uq_dialogue_lines_scene_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    scene_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    # RESTRICT: a character that still speaks cannot be deleted.
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("characters.id", ondelete="RESTRICT"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    # Emotion / delivery for this line only, e.g. "excited, whispering".
    style: Mapped[str] = mapped_column(Text, default="", server_default="")
    # M28: 0-2 ElevenLabs audio tags (`AUDIO_TAGS`, e.g. ["whispers"]); Gemini ignores them.
    audio_tags: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")

    scene: Mapped["Scene"] = relationship(back_populates="lines")
    # Never loaded (code reads `character_id`); it orders flushes: characters are inserted
    # before the lines that refer to them.
    speaker: Mapped["Character | None"] = relationship(lazy="raise")
    # See Scene.image_assets / current_image.
    audio_assets: Mapped[list["LineAudioAsset"]] = relationship(
        back_populates="line",
        order_by="LineAudioAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    current_audio: Mapped["LineAudioAsset | None"] = relationship(
        primaryjoin=(
            "and_(DialogueLine.id == foreign(LineAudioAsset.line_id), LineAudioAsset.is_current)"
        ),
        viewonly=True,
        lazy="selectin",
    )
