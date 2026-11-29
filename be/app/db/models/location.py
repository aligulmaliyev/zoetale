import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.series import Series


class Location(IdMixin, TimestampMixin, Base):
    """A place a series keeps coming back to: a name, an English description, and one
    reference image (uploaded, or saved from an approved scene image). Episode scenes set in
    it send that image with their image generation. Not versioned: a new image is a new
    location."""

    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "position",
            name="uq_locations_series_id_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    series_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    file_path: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)

    series: Mapped["Series"] = relationship(back_populates="locations")
