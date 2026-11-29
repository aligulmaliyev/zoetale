import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import (
    AmbientMode,
    MouthMotion,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)

if TYPE_CHECKING:
    from app.db.models.character import Character
    from app.db.models.location import Location
    from app.db.models.music_track import MusicTrack
    from app.db.models.project import Project


class Series(IdMixin, OwnedMixin, TimestampMixin, Base):
    """A show: the standards every episode inherits, and the characters they share."""

    __tablename__ = "series"
    __table_args__ = (
        enum_check("tts_provider", TtsProviderName),
        enum_check("video_resolution", VideoResolution),
        enum_check("mouth_motion", MouthMotion),
        enum_check("ambient_mode", AmbientMode),
        enum_check("quality_mode", QualityMode),
        enum_check("speech_pace", SpeechPace),
        CheckConstraint("image_candidates IN (1, 2)", name="image_candidates_range"),
        # M29: at most one character library per user.
        Index(
            "uq_series_owner_id_library",
            "owner_id",
            unique=True,
            postgresql_where=text("is_library"),
        ),
    )

    title: Mapped[str] = mapped_column(Text)
    # M29: the user's character library: a hidden series holding library characters (no
    # episodes; never listed with the series).
    is_library: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Script writer inputs shared by every episode.
    world_description: Mapped[str] = mapped_column(Text, default="", server_default="")
    tone: Mapped[str] = mapped_column(Text, default="", server_default="")
    target_audience: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Fixed once a character design version or an episode scene exists.
    language: Mapped[str] = mapped_column(Text)
    aspect_ratio: Mapped[str] = mapped_column(Text)
    style_prompt: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Every character voice and the narrator belong to this provider.
    tts_provider: Mapped[TtsProviderName] = mapped_column(TextEnum(TtsProviderName))
    # The narrator's voice and delivery instruction.
    voice_name: Mapped[str] = mapped_column(Text)
    narration_style: Mapped[str] = mapped_column(Text, default="", server_default="")
    target_episode_duration_seconds: Mapped[int] = mapped_column(Integer)
    # Default of "Burn in subtitles" for its episodes.
    is_subtitles_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # The clip (and render) resolution of every episode.
    video_resolution: Mapped[VideoResolution] = mapped_column(
        TextEnum(VideoResolution),
        default=VideoResolution.p720,
        server_default=VideoResolution.p720.value,
    )
    # Whether speaking characters move their mouths in AI clips (not lip-synced; M27:
    # closed by default, lip-sync clips move the lips with the speech).
    mouth_motion: Mapped[MouthMotion] = mapped_column(
        TextEnum(MouthMotion), default=MouthMotion.closed, server_default=MouthMotion.closed
    )
    # Default of every scene's ambient layer (a scene may override it).
    ambient_mode: Mapped[AmbientMode] = mapped_column(
        TextEnum(AmbientMode), default=AmbientMode.keep, server_default=AmbientMode.keep
    )
    # M33: automatic paid quality steps, and images drawn per generation (quality mode).
    quality_mode: Mapped[QualityMode] = mapped_column(
        TextEnum(QualityMode), default=QualityMode.off, server_default=QualityMode.off
    )
    image_candidates: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    # M36: start a scene's clip as soon as its image and speech are approved (episodes
    # inherit it; the series spending limit applies).
    auto_start_clips: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # M36: the pronunciation list, `[{"word", "say"}]`: each word respelled in the text sent
    # to TTS only.
    # M37: how fast the narrator speaks (narration projects; episodes use their series').
    speech_pace: Mapped[SpeechPace] = mapped_column(
        TextEnum(SpeechPace), default=SpeechPace.normal, server_default=SpeechPace.normal
    )
    pronunciations: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # The default music of every episode (approved tracks of its library; each optional),
    # and whether intro and outro play as their own title-card segments.
    music_intro_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    music_bed_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    music_outro_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    has_music_intro_outro: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    # Optional budget: paid work that would exceed it is refused (409).
    spending_limit_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    characters: Mapped[list["Character"]] = relationship(
        back_populates="series",
        order_by="Character.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    style_images: Mapped[list["SeriesStyleImage"]] = relationship(
        back_populates="series",
        order_by="SeriesStyleImage.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    locations: Mapped[list["Location"]] = relationship(
        back_populates="series",
        order_by="Location.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    music_tracks: Mapped[list["MusicTrack"]] = relationship(
        back_populates="series",
        order_by="MusicTrack.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
        foreign_keys="MusicTrack.series_id",
    )
    # Loaded explicitly (see `project_loading.get_series_scope`).
    episodes: Mapped[list["Project"]] = relationship(
        back_populates="series",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class SeriesStyleImage(IdMixin, TimestampMixin, Base):
    """An uploaded style reference image (not versioned, not approved)."""

    __tablename__ = "series_style_images"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "position",
            name="uq_series_style_images_series_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    file_path: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)

    series: Mapped["Series"] = relationship(back_populates="style_images")
