import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, OwnedMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import CostKind


class GenerationCost(IdMixin, OwnedMixin, TimestampMixin, Base):
    """The ledger of paid generations: one row per provider call that has a price (the
    placeholder providers write none). Never updated; kept when its job or episode goes."""

    __tablename__ = "generation_costs"
    __table_args__ = (enum_check("kind", CostKind),)

    series_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    # M36: indexed (reservations subtract each active job's recorded costs).
    job_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    kind: Mapped[CostKind] = mapped_column(TextEnum(CostKind))
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    # What was billed: token counts, generated seconds, images.
    units: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Null: the price is unknown (Voice Design has no published price); the call is still
    # recorded, and "Spent" says that it leaves something out.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
