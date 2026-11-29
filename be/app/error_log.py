"""M43: the API's recent errors, in this process only (the admin panel's health page).

At most `MAX_ERRORS` errors with a status of 400 or more, except 401 and 404 (signed out and
missing rows are everyday answers), each kept for a day. In memory on purpose: writing to
the database from the error handler would fail exactly when the database is down."""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

MAX_ERRORS = 5000
KEEP_FOR = timedelta(hours=24)
_IGNORED_STATUSES = frozenset({401, 404})


@dataclass(frozen=True)
class RecordedError:
    at: datetime
    status: int
    code: str
    method: str
    path: str
    request_id: str | None


_errors: deque[RecordedError] = deque(maxlen=MAX_ERRORS)


def record(*, status: int, code: str, method: str, path: str, request_id: str | None) -> None:
    if status < 400 or status in _IGNORED_STATUSES:
        return
    _errors.append(
        RecordedError(
            at=datetime.now(UTC),
            status=status,
            code=code,
            method=method,
            path=path,
            request_id=request_id,
        )
    )


def recent(now: datetime | None = None) -> list[RecordedError]:
    """The errors of the last day, oldest first."""
    since = (now or datetime.now(UTC)) - KEEP_FOR
    return [error for error in _errors if error.at >= since]


def clear() -> None:
    _errors.clear()
