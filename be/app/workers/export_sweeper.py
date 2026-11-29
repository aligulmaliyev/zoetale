"""Periodic deletion of series ZIP exports older than EXPORT_MAX_AGE_HOURS (CLAUDE.md §8
"Export"), next to the job runner. Not a job: the files are temporary and nothing in the
database refers to them.
"""

import asyncio
import logging
from contextlib import suppress

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.export_service import delete_expired_exports, delete_expired_remote_exports
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)

EXPORT_SWEEP_INTERVAL_SECONDS = 600.0


class ExportSweeper:
    def __init__(
        self,
        storage: LocalStorage,
        *,
        max_age_hours: float,
        interval_seconds: float = EXPORT_SWEEP_INTERVAL_SECONDS,
        sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._storage = storage
        # M49: with media in R2 the series to look at come from the database.
        self._sessionmaker = sessionmaker
        self._max_age_hours = max_age_hours
        self._interval_seconds = interval_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="export-sweeper")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def sweep_once(self) -> int:
        if self._storage.is_remote and self._sessionmaker is not None:
            async with self._sessionmaker() as session:
                deleted = await delete_expired_remote_exports(
                    session, self._storage, max_age_hours=self._max_age_hours
                )
        else:
            deleted = await asyncio.to_thread(
                delete_expired_exports, self._storage, max_age_hours=self._max_age_hours
            )
        if deleted:
            logger.info("Deleted %d expired series export(s)", deleted)
        return deleted

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.sweep_once()
            except Exception:
                logger.exception("Export cleanup sweep failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._interval_seconds)
