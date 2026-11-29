import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import ContentStatus, ShortFraming

if TYPE_CHECKING:
    from app.db.models.project import Project


class ShortVideo(IdMixin, TimestampMixin, Base):
    """A vertical short cut from a project's render: chosen scenes, reframed for 9:16, with
    word-by-word captions. Not versioned: each request is a new short; it can be deleted."""

    __tablename__ = "shorts"
    __table_args__ = (enum_check("status", ContentStatus), enum_check("framing", ShortFraming))

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # The render it was cut from (null once that render version is gone).
    render_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("render_assets.id", ondelete="SET NULL")
    )
    scene_ids: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    framing: Mapped[ShortFraming] = mapped_column(TextEnum(ShortFraming))
    has_captions: Mapped[bool] = mapped_column(default=True, server_default="true")
    # M45: the Zoetale end card follows the cut (the owner's plan when it was queued).
    has_end_card: Mapped[bool] = mapped_column(default=False, server_default="false")
    status: Mapped[ContentStatus] = mapped_column(
        TextEnum(ContentStatus), default=ContentStatus.draft, server_default=ContentStatus.draft
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)

    project: Mapped["Project"] = relationship(back_populates="shorts")
