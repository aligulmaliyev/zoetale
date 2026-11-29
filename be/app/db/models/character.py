import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import CharacterLikeness, CharacterSource, CharacterView, SpeechPace

if TYPE_CHECKING:
    from app.db.models.asset import CharacterDesignAsset
    from app.db.models.character_photo import CharacterPhoto
    from app.db.models.series import Series


class Character(IdMixin, TimestampMixin, Base):
    """A character of a series, with its own look (design views) and voice.

    It is ready for episodes when its main design and turnaround views are approved and
    its voice is valid (derived; there is no status column). An archived character keeps
    its place in existing casts but cannot join a cast until it is unarchived.
    """

    __tablename__ = "characters"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "position",
            name="uq_characters_series_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
        enum_check("source", CharacterSource),
        enum_check("speech_pace", SpeechPace),
        enum_check("likeness", CharacterLikeness),
    )

    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    personality: Mapped[str] = mapped_column(Text, default="", server_default="")
    visual_description: Mapped[str] = mapped_column(Text)
    # A voice ID of the series' TTS provider (`series.tts_provider`).
    voice_name: Mapped[str] = mapped_column(Text)
    # Delivery instruction for every line of this character (Gemini TTS).
    voice_style: Mapped[str] = mapped_column(Text, default="", server_default="")
    # The description its current designed voice was made from (Voice Design); null if none.
    voice_design_prompt: Mapped[str | None] = mapped_column(Text)
    # Set when archived: it stays in the episodes that cast it but cannot join a new cast.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M29: a library character's own style (the library series has none); null elsewhere.
    style_prompt: Mapped[str | None] = mapped_column(Text)
    # M29: described, or made from the user's photos (`photos`).
    source: Mapped[CharacterSource] = mapped_column(
        TextEnum(CharacterSource),
        default=CharacterSource.described,
        server_default=CharacterSource.described.value,
    )
    # M29: the library character this series character was copied from, and the library
    # views that copy used (`[{"view", "id"}]`), to tell when the library changed.
    library_character_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("characters.id", ondelete="SET NULL"), index=True
    )
    library_snapshot: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)
    # M29: when the user last confirmed the rights to the photos (required for every upload).
    photo_rights_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M37: how fast the character speaks, and how a main design from photos looks (null:
    # realistic 3D).
    speech_pace: Mapped[SpeechPace] = mapped_column(
        TextEnum(SpeechPace), default=SpeechPace.normal, server_default=SpeechPace.normal
    )
    likeness: Mapped[CharacterLikeness | None] = mapped_column(TextEnum(CharacterLikeness))

    series: Mapped["Series"] = relationship(back_populates="characters")
    # Every version of every view. Never loaded implicitly (see Scene.image_assets).
    design_assets: Mapped[list["CharacterDesignAsset"]] = relationship(
        back_populates="character",
        order_by="CharacterDesignAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    # The current version of each view (at most one per view). View-only: `asset_versions`
    # keeps it in step when a current version changes in this session.
    current_designs: Mapped[list["CharacterDesignAsset"]] = relationship(
        primaryjoin=(
            "and_(Character.id == foreign(CharacterDesignAsset.character_id), "
            "CharacterDesignAsset.is_current)"
        ),
        viewonly=True,
        lazy="selectin",
    )

    # M29: the user's photos of it (at most 3), in order.
    photos: Mapped[list["CharacterPhoto"]] = relationship(
        back_populates="character",
        order_by="CharacterPhoto.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    # M29: the library character it was copied from, with its current views (same owner:
    # only a visible library character can be copied). View-only. Self-referential: without
    # `join_depth` eager loading stops at Character -> Character (the copy's own loading path)
    # and the response would lazy-load it, which async sessions cannot do.
    library_character: Mapped["Character | None"] = relationship(
        remote_side="Character.id",
        foreign_keys=[library_character_id],
        viewonly=True,
        lazy="selectin",
        join_depth=2,
    )

    def current_design(self, view: CharacterView) -> "CharacterDesignAsset | None":
        return next((asset for asset in self.current_designs if asset.view is view), None)
