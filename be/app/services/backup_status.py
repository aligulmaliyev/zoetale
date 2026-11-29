"""M50 (D8): the backup script's status file, written by the deploy `backup.sh` on every
run: `{"at", "ok", "step", "message", "last_ok_at"}` (UTC times, ISO 8601; no secrets: a
step name and an exit code). Mounted read-only into the API at `BACKUP_STATUS_PATH`.
Unset, missing, or unreadable: unknown (the digest says so, no alert is raised)."""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

_MAX_BYTES = 16_384
_TEXT_MAX_CHARS = 300


@dataclass(frozen=True)
class BackupStatus:
    at: datetime
    is_ok: bool
    step: str
    message: str
    last_ok_at: datetime | None


def _time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def parse_backup_status(text: str) -> BackupStatus | None:
    """Pure: the file's content, or None when it is not a status."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    at = _time(data.get("at"))
    is_ok = data.get("ok")
    if at is None or not isinstance(is_ok, bool):
        return None
    last_ok_at = _time(data.get("last_ok_at")) or (at if is_ok else None)
    return BackupStatus(
        at=at,
        is_ok=is_ok,
        step=str(data.get("step") or "")[:_TEXT_MAX_CHARS],
        message=str(data.get("message") or "")[:_TEXT_MAX_CHARS],
        last_ok_at=last_ok_at,
    )


def read_backup_status(path: str) -> BackupStatus | None:
    if not path:
        return None
    file = Path(path)
    try:
        if file.stat().st_size > _MAX_BYTES:
            logger.warning("The backup status file is too large to read")
            return None
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        logger.warning("Could not read the backup status file", exc_info=True)
        return None
    status = parse_backup_status(text)
    if status is None:
        logger.warning("The backup status file is not a status")
    return status
