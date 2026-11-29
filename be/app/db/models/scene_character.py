import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.character import Character
    from app.db.models.scene import Scene


class SceneCharacter(IdMixin, TimestampMixin, Base):
    """A character that appears in an episode scene's image (a member of the cast).

    `position` orders the characters; their design views are sent in this order, so the
    first ones win when a scene has more than the image model accepts.
    """

    __tablename__ = "scene_characters"
    __table_args__ = (
        UniqueConstraint(
            "scene_id", "character_id", name="uq_scene_characters_scene_id_character_id"
        ),
        UniqueConstraint(
            "scene_id",
            "position",
            name="uq_scene_characters_scene_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    scene_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenes.id", ondelete="CASCADE"))
    character_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("characters.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)

    scene: Mapped["Scene"] = relationship(back_populates="character_links")
    # Never loaded (code reads `character_id`); it orders flushes: characters are inserted
    # before the links that refer to them.
    character: Mapped["Character"] = relationship(lazy="raise")
