import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from app.security.redaction import redact

_project_id: ContextVar[str | None] = ContextVar("project_id", default=None)
_scene_id: ContextVar[str | None] = ContextVar("scene_id", default=None)
_job_id: ContextVar[str | None] = ContextVar("job_id", default=None)
_series_id: ContextVar[str | None] = ContextVar("series_id", default=None)
# M41: the id of the HTTP request a line belongs to (`X-Request-ID`).
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

REQUEST_ID_HEADER = "X-Request-ID"

_CONTEXT_VARS: dict[str, ContextVar[str | None]] = {
    "project_id": _project_id,
    "scene_id": _scene_id,
    "job_id": _job_id,
    "series_id": _series_id,
    "request_id": _request_id,
}

# Loggers that install their own handlers; route them through the root JSON handler instead.
_THIRD_PARTY_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


class JsonFormatter(logging.Formatter):
    """One JSON object per line: timestamp, level, logger, message, plus any bound context.
    API keys are masked in the message and the exception (`redact`)."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, str] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key, context_var in _CONTEXT_VARS.items():
            value = context_var.get()
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def current_job_id() -> str | None:
    """M49: the id of the job this code runs for (set by the runner), or None."""
    return _job_id.get()


@contextmanager
def log_context(
    *,
    project_id: str | None = None,
    scene_id: str | None = None,
    job_id: str | None = None,
    series_id: str | None = None,
    request_id: str | None = None,
) -> Iterator[None]:
    """Attach ids to every log line emitted inside the block (task- and thread-safe)."""
    values = {
        "project_id": project_id,
        "scene_id": scene_id,
        "job_id": job_id,
        "series_id": series_id,
        "request_id": request_id,
    }
    tokens = [
        (_CONTEXT_VARS[key], _CONTEXT_VARS[key].set(value))
        for key, value in values.items()
        if value is not None
    ]
    try:
        yield
    finally:
        for context_var, token in reversed(tokens):
            context_var.reset(token)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(level)

    for name in _THIRD_PARTY_LOGGERS:
        third_party_logger = logging.getLogger(name)
        third_party_logger.handlers = []
        third_party_logger.propagate = True
