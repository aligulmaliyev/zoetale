import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import (
    AmbientMode,
    MouthMotion,
    MusicMode,
    ProjectFormat,
    ProjectStage,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)

if TYPE_CHECKING:
    from app.db.models.asset import RenderAsset
    from app.db.models.character import Character
    from app.db.models.episode_character import EpisodeCharacter
    from app.db.models.music_track import MusicTrack
    from app.db.models.project_character import ProjectCharacter
    from app.db.models.scene import Scene
    from app.db.models.series import Series
    from app.db.models.short import ShortVideo

# Settings a narration project keeps on its own row; an episode reads them from its series.
_NARRATION_ONLY_COLUMNS = (
    "language",
    "voice_name",
    "tts_provider",
    "narration_style",
    "aspect_ratio",
    "style_prompt",
    "video_resolution",
    "mouth_motion",
    "ambient_mode",
    "target_duration_seconds",
)
_NARRATION_COLUMNS_SET = " AND ".join(f"{name} IS NOT NULL" for name in _NARRATION_ONLY_COLUMNS)
_INHERITED_COLUMNS_NULL = " AND ".join(
    f"{name} IS NULL" for name in _NARRATION_ONLY_COLUMNS if name != "target_duration_seconds"
)


def _narration_default[T](context: Any, value: T) -> T | None:
    """M33: an insert's default for a narration-only quality column (episodes: null)."""
    parameters = context.get_current_parameters()
    return value if parameters.get("format", ProjectFormat.narration) == "narration" else None


class Project(IdMixin, OwnedMixin, TimestampMixin, Base):
    """A standalone narration project, or an episode (`format = cartoon`) of a series.

    Read an episode's settings through `project_settings.effective_settings`, never from
    these columns: an episode inherits them from its series.
    """

    __tablename__ = "projects"
    __table_args__ = (
        enum_check("stage", ProjectStage),
        enum_check("tts_provider", TtsProviderName),
        enum_check("format", ProjectFormat),
        enum_check("video_resolution", VideoResolution),
        enum_check("mouth_motion", MouthMotion),
        enum_check("ambient_mode", AmbientMode),
        enum_check("music_mode", MusicMode),
        enum_check("quality_mode", QualityMode),
        enum_check("speech_pace", SpeechPace),
        # M33: narration projects keep their own quality settings; episodes inherit them.
        CheckConstraint(
            "(format = 'narration' AND quality_mode IS NOT NULL "
            "AND image_candidates IN (1, 2)) "
            "OR (format = 'cartoon' AND quality_mode IS NULL AND image_candidates IS NULL)",
            name="quality_by_format",
        ),
        # Episodes: the series' music, none, or their own picks; narration projects: none
        # (null or off) or their own picks from their own library.
        CheckConstraint(
            "(format = 'cartoon' AND music_mode IS NOT NULL) OR (format = 'narration' AND "
            "(music_mode IS NULL OR music_mode IN ('off', 'custom')))",
            name="music_mode_by_format",
        ),
        CheckConstraint(
            "(series_id IS NOT NULL) = (format = 'cartoon')", name="episode_has_series"
        ),
        CheckConstraint(
            f"(format = 'narration' AND {_NARRATION_COLUMNS_SET} "
            "AND is_subtitles_enabled IS NULL) "
            f"OR (format = 'cartoon' AND {_INHERITED_COLUMNS_NULL})",
            name="settings_by_format",
        ),
    )

    title: Mapped[str] = mapped_column(Text)
    # Narration: the topic; episode: its synopsis.
    topic: Mapped[str] = mapped_column(Text)
    # narration: one narrator per scene; cartoon: an episode whose characters speak lines.
    format: Mapped[ProjectFormat] = mapped_column(
        TextEnum(ProjectFormat),
        default=ProjectFormat.narration,
        server_default=ProjectFormat.narration,
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    # Narration only (null for episodes):
    language: Mapped[str | None] = mapped_column(Text)
    # The narrator's voice; the provider `voice_name` belongs to.
    voice_name: Mapped[str | None] = mapped_column(Text)
    tts_provider: Mapped[TtsProviderName | None] = mapped_column(TextEnum(TtsProviderName))
    # Delivery instruction for the voice (Gemini TTS speech style).
    narration_style: Mapped[str | None] = mapped_column(Text)
    aspect_ratio: Mapped[str | None] = mapped_column(Text)
    style_prompt: Mapped[str | None] = mapped_column(Text)
    # The clip (and render) resolution, and whether mouths move in clips.
    video_resolution: Mapped[VideoResolution | None] = mapped_column(TextEnum(VideoResolution))
    mouth_motion: Mapped[MouthMotion | None] = mapped_column(TextEnum(MouthMotion))
    # Default of every scene's ambient layer (narration: `drop`, so it sounds as before M19).
    ambient_mode: Mapped[AmbientMode | None] = mapped_column(TextEnum(AmbientMode))
    # Narration: required. Episode: null means the series default.
    target_duration_seconds: Mapped[int | None] = mapped_column(Integer)
    # Episode only: null means the series default.
    is_subtitles_enabled: Mapped[bool | None] = mapped_column(Boolean)
    # M33, narration only (episodes: their series'): automatic paid quality steps, and
    # images drawn per generation.
    quality_mode: Mapped[QualityMode | None] = mapped_column(
        TextEnum(QualityMode), default=lambda context: _narration_default(context, "off")
    )
    image_candidates: Mapped[int | None] = mapped_column(
        SmallInteger, default=lambda context: _narration_default(context, 1)
    )
    # M36, narration only (episodes: their series'): start a scene's clip as soon as its image
    # and speech are approved, within what is left of the total the user saw when switching
    # it on (`auto_clips_remaining_usd`, lowered by each automatic clip's estimate).
    auto_start_clips: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Release 1.9, narration: numbers and names printed on clothing (a football kit) may
    # appear in its images; episodes keep false.
    allow_kit_text: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    auto_clips_remaining_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    # Episodes: the series' default music, none, or its own picks (`custom`). Narration
    # projects: null / `off` (no music) or `custom` (picks from their own library).
    music_mode: Mapped[MusicMode | None] = mapped_column(TextEnum(MusicMode))
    music_intro_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    music_bed_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    music_outro_track_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL", use_alter=True)
    )
    stage: Mapped[ProjectStage] = mapped_column(
        TextEnum(ProjectStage), default=ProjectStage.script, server_default=ProjectStage.script
    )
    # M33, narration projects: people, animals, places, or objects that recur, each with one
    # fixed English description added word for word to the image prompts of the scenes that
    # show it: `[{"id", "name", "description"}]`. Episodes keep it empty (their cast does
    # this).
    recurring_subjects: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # M36: the pronunciation list (narration; episodes use the
    # series'), `[{"word", "say"}]`: each word respelled in the text sent
    # to TTS only.
    # M37: how fast the narrator speaks (narration projects; episodes use their series').
    speech_pace: Mapped[SpeechPace] = mapped_column(
        TextEnum(SpeechPace), default=SpeechPace.normal, server_default=SpeechPace.normal
    )
    pronunciations: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )

    series: Mapped["Series | None"] = relationship(back_populates="episodes", lazy="selectin")
    scenes: Mapped[list["Scene"]] = relationship(
        back_populates="project",
        order_by="Scene.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    # Episodes only; always empty for narration.
    cast_links: Mapped[list["EpisodeCharacter"]] = relationship(
        back_populates="project",
        order_by="EpisodeCharacter.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    # M34: narration projects only: the library characters its scene images may show.
    library_cast_links: Mapped[list["ProjectCharacter"]] = relationship(
        back_populates="project",
        order_by="ProjectCharacter.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    render_assets: Mapped[list["RenderAsset"]] = relationship(
        back_populates="project",
        order_by="RenderAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    # See Scene.current_image: only the current version is loaded with the project.
    current_render: Mapped["RenderAsset | None"] = relationship(
        primaryjoin=("and_(Project.id == foreign(RenderAsset.project_id), RenderAsset.is_current)"),
        viewonly=True,
        lazy="selectin",
    )
    # Narration projects only: their own music library (episodes use their series').
    music_tracks: Mapped[list["MusicTrack"]] = relationship(
        back_populates="project",
        order_by="MusicTrack.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
        foreign_keys="MusicTrack.project_id",
    )
    shorts: Mapped[list["ShortVideo"]] = relationship(
        back_populates="project",
        order_by="ShortVideo.created_at.desc()",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    @property
    def is_cartoon(self) -> bool:
        return self.format is ProjectFormat.cartoon

    @property
    def cast(self) -> list["Character"]:
        """The episode's cast in order (characters of its series); empty for narration."""
        if self.series is None:
            return []
        by_id = {character.id: character for character in self.series.characters}
        return [by_id[link.character_id] for link in self.cast_links if link.character_id in by_id]

    @property
    def library_cast(self) -> list["Character"]:
        """M34: a narration project's library characters in order; empty for episodes."""
        return [link.character for link in self.library_cast_links]

    @property
    def scene_cast(self) -> list["Character"]:
        """The characters its scene images may show: an episode's cast, or (M34) a
        narration project's library characters."""
        return self.cast if self.is_cartoon else self.library_cast
