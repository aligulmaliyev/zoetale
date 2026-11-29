import uuid
from typing import Any

from sqlalchemy import ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class PublishKit(IdMixin, TimestampMixin, Base):
    """What a project's video needs to be posted (§8 "Publish kit"): a title, description,
    tags, chapters (from the render's scene timeline), and a thumbnail. One per project,
    written by a job and edited by the user; a new thumbnail is a new file."""

    __tablename__ = "publish_kits"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True
    )
    title: Mapped[str] = mapped_column(Text, default="", server_default="")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    tags: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    # [{"start_ms", "title"}], the first at 0; empty without a render timeline.
    chapters: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    thumbnail_path: Mapped[str | None] = mapped_column(Text)
