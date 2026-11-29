import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.character import Character
    from app.db.models.project import Project


class EpisodeCharacter(IdMixin, TimestampMixin, Base):
    """A member of an episode's cast: a character of its series, in cast order."""

    __tablename__ = "episode_characters"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "character_id", name="uq_episode_characters_project_id_character_id"
        ),
        UniqueConstraint(
            "project_id",
            "position",
            name="uq_episode_characters_project_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    # RESTRICT: a character in a cast cannot be deleted.
    character_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("characters.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)

    project: Mapped["Project"] = relationship(back_populates="cast_links")
    # Never loaded (code reads `character_id`); it orders flushes.
    character: Mapped["Character"] = relationship(lazy="raise")
