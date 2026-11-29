import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import AmbientMode, ClipSource, ContentStatus, EndFrameMode, SceneShot

if TYPE_CHECKING:
    from app.db.models.asset import AudioAsset, ImageAsset, VideoClipAsset
    from app.db.models.dialogue_line import DialogueLine
    from app.db.models.project import Project
    from app.db.models.scene_character import SceneCharacter


class Scene(IdMixin, TimestampMixin, Base):
    __tablename__ = "scenes"
    __table_args__ = (
        # Deferred so scenes can be reordered inside one transaction without transient collisions.
        UniqueConstraint(
            "project_id",
            "position",
            name="uq_scenes_project_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
        enum_check("script_status", ContentStatus),
        enum_check("ambient_mode", AmbientMode),
        enum_check("clip_source", ClipSource),
        enum_check("shot", SceneShot),
        enum_check("end_frame", EndFrameMode),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    # Narration mode only; empty ('') in cartoon mode, where `lines` hold the speech.
    narration: Mapped[str] = mapped_column(Text)
    image_prompt: Mapped[str] = mapped_column(Text)
    # English: what moves in the scene's clip (Animation stage); '' until written.
    motion_prompt: Mapped[str] = mapped_column(Text, default="", server_default="")
    # English: the ambient sounds of the scene (M27), written with the motion prompt; the
    # input of a generated ambience (M31). Wan clips have no sound of their own.
    ambience_prompt: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Keep or drop the clip's own sound; null: the project's (series') default.
    ambient_mode: Mapped[AmbientMode | None] = mapped_column(TextEnum(AmbientMode))
    # Budget mode: `camera` makes the next clip a free camera move over the still.
    clip_source: Mapped[ClipSource] = mapped_column(
        TextEnum(ClipSource), default=ClipSource.ai, server_default=ClipSource.ai
    )
    # M32, episodes: the writer's shot plan (null for narration and scenes added by hand).
    shot: Mapped[SceneShot | None] = mapped_column(TextEnum(SceneShot))
    has_dialogue_on_screen: Mapped[bool | None] = mapped_column(Boolean)
    # Release 1.9: a crowd far behind the main subjects is allowed in the image (a stadium);
    # otherwise the prompt keeps everyone else out of the picture.
    has_background_crowd: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    # M33 Q6: the AI clip ends on the end-frame image (`current_end_frame`), an edit of the
    # approved image showing `end_state` (one English sentence, written with the motion
    # prompt and editable).
    end_frame: Mapped[EndFrameMode] = mapped_column(
        TextEnum(EndFrameMode), default=EndFrameMode.off, server_default=EndFrameMode.off
    )
    end_state: Mapped[str] = mapped_column(Text, default="", server_default="")
    # M33, narration scenes: the ids of the project's recurring subjects its image shows.
    subject_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    # Episodes: the series location the scene is set in (its image is a reference).
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("locations.id", ondelete="RESTRICT"), index=True
    )
    script_status: Mapped[ContentStatus] = mapped_column(
        TextEnum(ContentStatus),
        default=ContentStatus.pending_approval,
        server_default=ContentStatus.pending_approval,
    )

    project: Mapped["Project"] = relationship(back_populates="scenes")
    # Every version. Never loaded implicitly: the history is read with an explicit query
    # (`asset_versions.list_versions`), so loading a project never pulls in old versions.
    image_assets: Mapped[list["ImageAsset"]] = relationship(
        back_populates="scene",
        order_by="ImageAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    audio_assets: Mapped[list["AudioAsset"]] = relationship(
        back_populates="scene",
        order_by="AudioAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    clip_assets: Mapped[list["VideoClipAsset"]] = relationship(
        back_populates="scene",
        order_by="VideoClipAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    # Only the current version is loaded with the project. View-only: `asset_versions`
    # keeps it in step when the current version changes in this session.
    current_image: Mapped["ImageAsset | None"] = relationship(
        primaryjoin="and_(Scene.id == foreign(ImageAsset.scene_id), ImageAsset.is_current, "
        "ImageAsset.kind == 'scene')",
        viewonly=True,
        lazy="selectin",
    )
    # M33 Q6: the current end-frame image of the scene's AI clip.
    current_end_frame: Mapped["ImageAsset | None"] = relationship(
        primaryjoin="and_(Scene.id == foreign(ImageAsset.scene_id), ImageAsset.is_current, "
        "ImageAsset.kind == 'end_frame')",
        viewonly=True,
        lazy="selectin",
    )
    current_audio: Mapped["AudioAsset | None"] = relationship(
        primaryjoin="and_(Scene.id == foreign(AudioAsset.scene_id), AudioAsset.is_current)",
        viewonly=True,
        lazy="selectin",
    )
    current_clip: Mapped["VideoClipAsset | None"] = relationship(
        primaryjoin="and_(Scene.id == foreign(VideoClipAsset.scene_id), VideoClipAsset.is_current)",
        viewonly=True,
        lazy="selectin",
    )
    # Cartoon mode only: the dialogue, and the characters that appear in the image.
    lines: Mapped[list["DialogueLine"]] = relationship(
        back_populates="scene",
        order_by="DialogueLine.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    character_links: Mapped[list["SceneCharacter"]] = relationship(
        back_populates="scene",
        order_by="SceneCharacter.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    @property
    def character_ids(self) -> list[uuid.UUID]:
        """The characters in the scene's image, in reference order."""
        return [link.character_id for link in self.character_links]
