import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import CastLook

if TYPE_CHECKING:
    from app.db.models.character import Character
    from app.db.models.project import Project


class ProjectCharacter(IdMixin, TimestampMixin, Base):
    """M34: a library character a narration project's scene images may show, in cast order.

    Visual only: no lines, no voice, no copy. The character stays in its owner's library;
    the scene images send its approved design views as references.
    """

    __tablename__ = "project_characters"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "character_id", name="uq_project_characters_project_id_character_id"
        ),
        UniqueConstraint(
            "project_id",
            "position",
            name="uq_project_characters_project_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
        enum_check("look", CastLook),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    # RESTRICT: a library character in a narration cast cannot be deleted.
    character_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("characters.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    # M34b: `project_style` keeps the character's identity but draws it in the project's
    # style; `library` draws it as its views show it. Changing it sends the images of the
    # scenes that show the character to draft.
    look: Mapped[CastLook] = mapped_column(
        TextEnum(CastLook), default=CastLook.library, server_default=CastLook.library
    )

    project: Mapped["Project"] = relationship(back_populates="library_cast_links")
    # Loaded with the project (at most 4 characters, with their current design views).
    character: Mapped["Character"] = relationship(lazy="selectin")
