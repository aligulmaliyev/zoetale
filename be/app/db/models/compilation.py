import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.asset import CompilationRenderAsset
    from app.db.models.project import Project

DEFAULT_TITLE_CARD_SECONDS = 3


class Compilation(IdMixin, TimestampMixin, Base):
    """Completed episodes of a series in the user's order, rendered as one video, with an
    optional title card before each episode."""

    __tablename__ = "compilations"

    series_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(Text)
    has_title_cards: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    title_card_seconds: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_TITLE_CARD_SECONDS,
        server_default=str(DEFAULT_TITLE_CARD_SECONDS),
    )

    episode_links: Mapped[list["CompilationEpisode"]] = relationship(
        back_populates="compilation",
        order_by="CompilationEpisode.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    render_assets: Mapped[list["CompilationRenderAsset"]] = relationship(
        back_populates="compilation",
        order_by="CompilationRenderAsset.version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )
    # See Project.current_render: only the current version is loaded.
    current_render: Mapped["CompilationRenderAsset | None"] = relationship(
        primaryjoin=(
            "and_(Compilation.id == foreign(CompilationRenderAsset.compilation_id), "
            "CompilationRenderAsset.is_current)"
        ),
        viewonly=True,
        lazy="selectin",
    )

    @property
    def project_ids(self) -> list[uuid.UUID]:
        """The episodes in compilation order."""
        return [link.project_id for link in self.episode_links]


class CompilationEpisode(IdMixin, TimestampMixin, Base):
    """An episode of a compilation, at its position."""

    __tablename__ = "compilation_episodes"
    __table_args__ = (
        UniqueConstraint(
            "compilation_id", "project_id", name="uq_compilation_episodes_compilation_id_project_id"
        ),
        UniqueConstraint(
            "compilation_id",
            "position",
            name="uq_compilation_episodes_compilation_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    compilation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("compilations.id", ondelete="CASCADE")
    )
    # Deleting an episode removes it from its compilations.
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)

    compilation: Mapped["Compilation"] = relationship(back_populates="episode_links")
    # Never loaded (code reads `project_id`); it orders flushes.
    project: Mapped["Project"] = relationship(lazy="raise")
