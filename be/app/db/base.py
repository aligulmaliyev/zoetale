import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Dialect, ForeignKey, MetaData, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Fetch server-generated values (e.g. `updated_at`) with RETURNING on every flush, so
    # objects stay readable after a commit without an implicit (async-unsafe) lazy load.
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012  (typed Any by SQLAlchemy)


# The first admin: created by the accounts migration (M21) with no Google identity, it owns
# every row made before accounts existed; the first sign-in with INITIAL_ADMIN_EMAIL
# claims it.
FIRST_ADMIN_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")


class OwnedMixin:
    """A root row belongs to a user (CLAUDE.md §5 "Accounts and ownership"); its children
    belong to it. Deleting a user never cascades: account deletion removes their work
    explicitly (files, Google voices)."""

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True, sort_order=-5
    )


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, sort_order=-10)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), sort_order=100
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), sort_order=100
    )


class TextEnum[EnumT: StrEnum](TypeDecorator[EnumT]):
    """Stores a StrEnum as plain TEXT (no native ENUM), returning enum members on load."""

    impl = Text
    cache_ok = True

    def __init__(self, enum_class: type[EnumT]) -> None:
        super().__init__()
        self.enum_class = enum_class

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return self.enum_class(value).value

    def process_result_value(self, value: Any, dialect: Dialect) -> EnumT | None:
        if value is None:
            return None
        return self.enum_class(value)


def enum_check(column_name: str, enum_class: type[StrEnum]) -> CheckConstraint:
    """CHECK constraint restricting a TEXT column to the enum's values."""
    allowed_values = ", ".join(f"'{member.value}'" for member in enum_class)
    return CheckConstraint(f"{column_name} IN ({allowed_values})", name=f"{column_name}_valid")
