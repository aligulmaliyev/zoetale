"""M38 (M23): counts users' files again, next to the job runner: every minute the users
whose count is stale (a job wrote files, something was deleted) or missing, and every 6
hours everyone (so a drift from anything else is fixed). Not a job: it changes nothing but
the count.

M49: every sweep (the first at start-up) also logs the disk's level (`disk_usage_*`) and
removes work dirs left in `tmp/jobs/` (a crash, a killed process): a job's dir once the job
is no longer running, any other dir (an upload, the CLI) after
`OTHER_WORKSPACE_MAX_AGE`; a running job's dir older than `TMP_JOB_MAX_AGE_HOURS` is logged."""

import asyncio
import logging
import shutil
import time
import uuid
from contextlib import suppress
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import JobStatus
from app.db.models.job import Job
from app.services.disk_usage import disk_monitor
from app.services.storage_usage import reconcile, users_to_reconcile
from app.storage.local import LocalStorage, is_workspace_in_use

logger = logging.getLogger(__name__)

STORAGE_SWEEP_INTERVAL_SECONDS = 60.0
RECONCILE_EVERYONE_AFTER = timedelta(hours=6)
# A work dir that is not a job's (an upload, the CLI) is left over after this long.
OTHER_WORKSPACE_MAX_AGE = timedelta(hours=1)
# A running job's work dir older than this is logged (a job stuck, or one far too long).
TMP_JOB_MAX_AGE_HOURS = 6


class StorageSweeper:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        storage: LocalStorage,
        *,
        interval_seconds: float = STORAGE_SWEEP_INTERVAL_SECONDS,
        everyone_after: timedelta = RECONCILE_EVERYONE_AFTER,
        disk_warn_percent: float = 80.0,
        disk_critical_percent: float = 90.0,
    ) -> None:
        self._disk_warn_percent = disk_warn_percent
        self._disk_critical_percent = disk_critical_percent
        self._sessionmaker = sessionmaker
        self._storage = storage
        self._interval_seconds = interval_seconds
        self._everyone_after = everyone_after
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="storage-sweeper")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def sweep_once(self) -> int:
        """Report the disk, remove left-over work dirs, and reconcile every user due;
        returns how many users were counted."""
        try:
            await asyncio.to_thread(
                disk_monitor.report,
                self._storage.root,
                warn_percent=self._disk_warn_percent,
                critical_percent=self._disk_critical_percent,
            )
        except OSError:
            logger.exception("Could not read the disk usage")
        try:
            async with self._sessionmaker() as session:
                await sweep_workspaces(session, self._storage)
        except Exception:
            logger.exception("Could not sweep the work dirs")
        async with self._sessionmaker() as session:
            user_ids = await users_to_reconcile(session, everyone_after=self._everyone_after)
        for user_id in user_ids:
            if self._stop.is_set():
                break
            try:
                async with self._sessionmaker() as session:
                    await reconcile(session, self._storage, user_id)
            except Exception:
                logger.exception("Could not count the storage of user %s", user_id)
        return len(user_ids)

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.sweep_once()
            except Exception:
                logger.exception("Storage sweep failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._interval_seconds)


async def sweep_workspaces(
    session: AsyncSession, storage: LocalStorage, *, now: float | None = None
) -> list[str]:
    """Remove the work dirs in `tmp/jobs/` nobody uses any more; returns their names."""
    root = storage.workspaces_root
    entries = await asyncio.to_thread(_workspace_entries, root)
    if not entries:
        return []
    job_ids = {name_id for name, _ in entries if (name_id := _job_id_of(name)) is not None}
    running = (
        set(
            await session.scalars(
                select(Job.id).where(Job.id.in_(job_ids), Job.status == JobStatus.running)
            )
        )
        if job_ids
        else set()
    )
    moment = time.time() if now is None else now
    removed: list[str] = []
    for name, modified in entries:
        path = root / name
        if is_workspace_in_use(path):
            continue
        job_id = _job_id_of(name)
        age_seconds = moment - modified
        if job_id is not None and job_id in running:
            if age_seconds > TMP_JOB_MAX_AGE_HOURS * 3600:
                logger.warning(
                    "tmp_job_dir_old: the work dir of running job %s is %.1f hours old",
                    name,
                    age_seconds / 3600,
                )
            continue
        if job_id is None and age_seconds < OTHER_WORKSPACE_MAX_AGE.total_seconds():
            continue
        await asyncio.to_thread(shutil.rmtree, path, True)
        removed.append(name)
    if removed:
        logger.info("Removed %d left-over work dir(s) from tmp/jobs", len(removed))
    return removed


def _workspace_entries(root: Path) -> list[tuple[str, float]]:
    if not root.is_dir():
        return []
    entries = []
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            with suppress(OSError):
                entries.append((path.name, path.stat().st_mtime))
    return entries


def _job_id_of(name: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(name)
    except ValueError:
        return None
