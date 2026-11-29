import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import (
    CharacterView,
    ContentStatus,
    ImageKind,
    VideoProviderName,
    VideoResolution,
)

if TYPE_CHECKING:
    from app.db.models.character import Character
    from app.db.models.compilation import Compilation
    from app.db.models.dialogue_line import DialogueLine
    from app.db.models.project import Project
    from app.db.models.scene import Scene


class _VersionedAssetMixin:
    version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[ContentStatus] = mapped_column(
        TextEnum(ContentStatus), default=ContentStatus.draft, server_default=ContentStatus.draft
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)


def _one_current_per(table_name: str, owner_column: str) -> Index:
    """Partial unique index: at most one is_current row per owner."""
    return Index(
        f"uq_{table_name}_{owner_column}_current",
        owner_column,
        unique=True,
        postgresql_where=text("is_current"),
    )


class ImageAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    __tablename__ = "image_assets"
    __table_args__ = (
        UniqueConstraint("scene_id", "version", name="uq_image_assets_scene_id_version"),
        # M33 Q6: one current version per scene and kind (the scene image, its end frame).
        Index(
            "uq_image_assets_scene_id_kind_current",
            "scene_id",
            "kind",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        enum_check("status", ContentStatus),
        enum_check("kind", ImageKind),
    )

    scene_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    # M33 Q6: the scene's image or its clip's end frame. Versions of both kinds share the
    # scene's numbering (and so its file names).
    kind: Mapped[ImageKind] = mapped_column(
        TextEnum(ImageKind), default=ImageKind.scene, server_default=ImageKind.scene
    )
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    # Every reference image sent for this version, in order: `{"type": ..., "id": ...}` with
    # type `image` (scene 1's image), `character_design`, or `style_image`. Set when the
    # generation starts; reopening a completed episode compares it (§5).
    reference_snapshot: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # M26: where each character shown in an episode scene is in this image, for lip-sync
    # clips with several characters: `[{"character_id", "box": [ymin, xmin, ymax, xmax]
    # (0-1000) or null (not visible), "source": "detected" | "edited"}]`. Null until
    # detected (`detect_character_regions`); a new version starts without.
    character_regions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # M32: what the image check found (`review_scene_image`): {"issues": [{"code",
    # "detail"}], "job_id"}; null until checked.
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # M52: an image the user uploaded: when they confirmed that every person in it agreed
    # to the use of their likeness (`LIKENESS_CONSENT_TEXT`); null for generated images.
    likeness_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    scene: Mapped["Scene"] = relationship(back_populates="image_assets")


class AudioAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    __tablename__ = "audio_assets"
    __table_args__ = (
        UniqueConstraint("scene_id", "version", name="uq_audio_assets_scene_id_version"),
        _one_current_per("audio_assets", "scene_id"),
        enum_check("status", ContentStatus),
    )

    scene_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    subtitle_path: Mapped[str | None] = mapped_column(Text)
    # M28: real word timings (`[{word, start_ms, end_ms}]`, JSON) when the engine gave them.
    words_path: Mapped[str | None] = mapped_column(Text)
    # M33: what the checks found (pitch, transcript) and an automatic redo; null until
    # checked.
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    scene: Mapped["Scene"] = relationship(back_populates="audio_assets")


class VideoClipAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    """One version of a scene's animated clip: video only, every segment joined."""

    __tablename__ = "video_clip_assets"
    __table_args__ = (
        UniqueConstraint("scene_id", "version", name="uq_video_clip_assets_scene_id_version"),
        _one_current_per("video_clip_assets", "scene_id"),
        enum_check("status", ContentStatus),
        enum_check("provider", VideoProviderName),
        enum_check("resolution", VideoResolution),
    )

    scene_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    # The full video prompt sent (motion prompt, mouth instruction, format).
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    # `[{"type": "scene_image", "id": ...}]`: the image the clip starts from.
    reference_snapshot: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    provider: Mapped[VideoProviderName] = mapped_column(TextEnum(VideoProviderName))
    model: Mapped[str] = mapped_column(Text)
    resolution: Mapped[VideoResolution] = mapped_column(TextEnum(VideoResolution))
    # The plan: the length of each segment in seconds, e.g. [8, 6].
    segment_seconds: Mapped[list[int]] = mapped_column(JSONB)
    # The scene length the plan covers: audio duration + padding.
    target_duration_ms: Mapped[int] = mapped_column(Integer)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # The sound the provider generated with the segments, joined like the video (the clip
    # file itself is video only); null when there is none (older clips until restored).
    ambience_path: Mapped[str | None] = mapped_column(Text)
    # M33: what the clip check found: the frames looked at and the issues; null until
    # checked (camera moves and uploads never are).
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # M37: what the engine was asked to sample with, `{"seed", "nag": {"prompt", "scale",
    # "tau", "alpha"} | null}`; null for camera moves, uploads, and clips before M37.
    generation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    scene: Mapped["Scene"] = relationship(back_populates="clip_assets")


class RenderAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    __tablename__ = "render_assets"
    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_render_assets_project_id_version"),
        _one_current_per("render_assets", "project_id"),
        enum_check("status", ContentStatus),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # The merged SRT of the render, kept whether or not it was burned in; null for renders
    # made before M18 and for renders without subtitles.
    subtitle_path: Mapped[str | None] = mapped_column(Text)
    # The music it was rendered with: `[{"role": ..., "id": ...}]` (empty: none).
    # Where each scene sits in the video: [{"scene_id", "start_ms", "end_ms"}]; null for renders
    # made before it was recorded (Shorts need it).
    scene_timeline: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    music_snapshot: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # M45: the Zoetale end card follows the last scene (the owner's plan when it was queued).
    has_end_card: Mapped[bool] = mapped_column(default=False, server_default="false")

    project: Mapped["Project"] = relationship(back_populates="render_assets")


class CompilationRenderAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    """One version of a compilation's video: its episodes' renders (and title cards)."""

    __tablename__ = "compilation_render_assets"
    __table_args__ = (
        UniqueConstraint(
            "compilation_id", "version", name="uq_compilation_render_assets_compilation_id_version"
        ),
        _one_current_per("compilation_render_assets", "compilation_id"),
        enum_check("status", ContentStatus),
    )

    compilation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("compilations.id", ondelete="CASCADE")
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # The episode render asset ids used, in order; set when the render starts.
    render_snapshot: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    # M45: one Zoetale end card at the end (the owner's plan when it was queued).
    has_end_card: Mapped[bool] = mapped_column(default=False, server_default="false")

    compilation: Mapped["Compilation"] = relationship(back_populates="render_assets")


class CharacterDesignAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    """One version of one design view of a series character (main or turnaround)."""

    __tablename__ = "character_design_assets"
    __table_args__ = (
        UniqueConstraint(
            "character_id",
            "view",
            "version",
            name="uq_character_design_assets_character_id_view_version",
        ),
        Index(
            "uq_character_design_assets_character_id_view_current",
            "character_id",
            "view",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        enum_check("status", ContentStatus),
        enum_check("view", CharacterView),
    )

    character_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"))
    view: Mapped[CharacterView] = mapped_column(TextEnum(CharacterView))
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    # The references sent for this version (a turnaround view: the main design it was made
    # from, and the style images); see ImageAsset.reference_snapshot.
    reference_snapshot: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )

    character: Mapped["Character"] = relationship(back_populates="design_assets")


class LineAudioAsset(IdMixin, TimestampMixin, _VersionedAssetMixin, Base):
    """The audio of one dialogue line; a scene's audio is assembled from these at render."""

    __tablename__ = "line_audio_assets"
    __table_args__ = (
        UniqueConstraint("line_id", "version", name="uq_line_audio_assets_line_id_version"),
        _one_current_per("line_audio_assets", "line_id"),
        enum_check("status", ContentStatus),
    )

    line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dialogue_lines.id", ondelete="CASCADE"))
    # The exact text, voice ID, and style instruction used for this version.
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    voice_snapshot: Mapped[str | None] = mapped_column(Text)
    style_snapshot: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    subtitle_path: Mapped[str | None] = mapped_column(Text)
    # M28: real word timings (`[{word, start_ms, end_ms}]`, JSON) when the engine gave them.
    words_path: Mapped[str | None] = mapped_column(Text)
    # M33: what the checks found (pitch, transcript) and an automatic redo; null until
    # checked.
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    line: Mapped["DialogueLine"] = relationship(back_populates="audio_assets")
