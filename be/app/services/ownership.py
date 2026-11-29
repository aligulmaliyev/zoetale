"""Whose data a request may touch (CLAUDE.md §5 "Accounts and ownership").

A signed-in request acts as its user (`acting_as`, set by the API's `require_member`
dependency for the whole request). Every root row (series, projects, jobs, ...) is loaded
through a check here: another user's row is "not found" (404), never "forbidden", so its
existence is not revealed. Children are reached only through their root.

Outside a request (the job runner, sweepers, the CLI, tests of services) nothing is set:
that code works on ids it got from rows it was given, and sees every row.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Select
from sqlalchemy.orm import InstrumentedAttribute

_current_owner: ContextVar[uuid.UUID | None] = ContextVar("current_owner", default=None)


@contextmanager
def acting_as(owner_id: uuid.UUID) -> Iterator[None]:
    """Everything inside acts as `owner_id`: loads see only their rows."""
    token = _current_owner.set(owner_id)
    try:
        yield
    finally:
        _current_owner.reset(token)


def current_owner_id() -> uuid.UUID | None:
    """The user the current request acts as; None outside a request."""
    return _current_owner.get()


def is_visible(owner_id: uuid.UUID) -> bool:
    """Whether a row with this owner may be seen now."""
    current = _current_owner.get()
    return current is None or current == owner_id


def only_visible[T: Any](
    statement: Select[T], owner_column: InstrumentedAttribute[uuid.UUID]
) -> Select[T]:
    """`statement` limited to the current user's rows (unchanged outside a request)."""
    current = _current_owner.get()
    return statement if current is None else statement.where(owner_column == current)
