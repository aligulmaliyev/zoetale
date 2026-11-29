"""M49 (A): how full the disk under STORAGE_ROOT is, and what happens when it fills up.

The server's disk is shared with another product: a full disk would stop both. Three
levels from the used percentage (`DISK_WARN_PERCENT`, `DISK_CRITICAL_PERCENT`):

- `ok`;
- `warning`: a log line (`disk_usage_warning`) the server's log stack collects, and a
  banner in the admin panel;
- `critical`: the same (`disk_usage_critical`), and queueing work that writes files, and
  every upload, is `503 storage_full` before anything is written. Reading stays possible
  and work already queued runs on.

`shutil.disk_usage` is a cheap `statvfs`; it is still read at most every
`DISK_USAGE_CACHE_SECONDS`, since every state-changing request asks.
"""

import logging
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from app.errors import StorageFullError

logger = logging.getLogger(__name__)

DISK_USAGE_CACHE_SECONDS = 30.0
# A level above `ok` is logged again after this long (the first time at once).
DISK_ALERT_REPEAT_SECONDS = 600.0
STORAGE_FULL_RETRY_AFTER_SECONDS = 300
STORAGE_FULL_MESSAGE = (
    "The server is running out of disk space, so new work that makes files is paused. "
    "Your existing work stays available; try again later."
)


class DiskLevel(StrEnum):
    ok = "ok"
    warning = "warning"
    critical = "critical"


@dataclass(frozen=True)
class DiskUsage:
    total_bytes: int
    used_bytes: int
    free_bytes: int

    @property
    def used_percent(self) -> float:
        return 100.0 * self.used_bytes / self.total_bytes if self.total_bytes else 0.0


def disk_level(percent: float, *, warn_percent: float, critical_percent: float) -> DiskLevel:
    """Pure: the level of a used percentage."""
    if percent >= critical_percent:
        return DiskLevel.critical
    if percent >= warn_percent:
        return DiskLevel.warning
    return DiskLevel.ok


def read_disk_usage(path: Path) -> DiskUsage:
    """The filesystem holding `path` (the nearest existing parent)."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return DiskUsage(total_bytes=usage.total, used_bytes=usage.used, free_bytes=usage.free)


class DiskMonitor:
    """The disk's usage, cached; one per process (`disk_monitor`)."""

    def __init__(
        self,
        *,
        reader: Callable[[Path], DiskUsage] = read_disk_usage,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._reader = reader
        self._clock = clock
        self._cached: tuple[Path, float, DiskUsage] | None = None
        self._last_alert: dict[DiskLevel, float] = {}
        self._last_level = DiskLevel.ok

    def usage(self, path: Path) -> DiskUsage:
        now = self._clock()
        if (
            self._cached is not None
            and self._cached[0] == path
            and now - self._cached[1] < DISK_USAGE_CACHE_SECONDS
        ):
            return self._cached[2]
        usage = self._reader(path)
        self._cached = (path, now, usage)
        return usage

    def level(self, path: Path, *, warn_percent: float, critical_percent: float) -> DiskLevel:
        return disk_level(
            self.usage(path).used_percent,
            warn_percent=warn_percent,
            critical_percent=critical_percent,
        )

    def report(self, path: Path, *, warn_percent: float, critical_percent: float) -> DiskLevel:
        """Log the level when it is above `ok` (at most every DISK_ALERT_REPEAT_SECONDS per
        level) and once when it drops back to `ok`. Called by the storage sweeper."""
        usage = self.usage(path)
        level = disk_level(
            usage.used_percent, warn_percent=warn_percent, critical_percent=critical_percent
        )
        now = self._clock()
        if level is not DiskLevel.ok:
            last = self._last_alert.get(level)
            if last is None or now - last >= DISK_ALERT_REPEAT_SECONDS:
                self._last_alert[level] = now
                log = logger.error if level is DiskLevel.critical else logger.warning
                log(
                    "disk_usage_%s: %.1f%% of the storage disk is used (%d bytes free)",
                    level.value,
                    usage.used_percent,
                    usage.free_bytes,
                )
        elif self._last_level is not DiskLevel.ok:
            self._last_alert.clear()
            logger.info("disk_usage_ok: %.1f%% of the storage disk is used", usage.used_percent)
        self._last_level = level
        return level


disk_monitor = DiskMonitor()


def storage_full_error() -> StorageFullError:
    return StorageFullError(
        STORAGE_FULL_MESSAGE,
        {"reason": "storage_full"},
        retry_after_seconds=STORAGE_FULL_RETRY_AFTER_SECONDS,
    )


def directory_bytes(path: Path) -> int:
    """Bytes of every file under `path` (0 when it does not exist); each inode once."""
    total = 0
    seen: set[tuple[int, int]] = set()
    for directory, _, files in os.walk(path):
        for name in files:
            try:
                stat = os.lstat(os.path.join(directory, name))
            except OSError:
                continue
            key = (stat.st_dev, stat.st_ino)
            if key not in seen:
                seen.add(key)
                total += stat.st_size
    return total
