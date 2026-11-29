"""Periodic cleanup of Voice Design voices (CLAUDE.md §8), next to the job runner.

Not a job: every `VOICE_DELETION_INTERVAL_SECONDS` it releases expired candidates and
deletes released voices on Google, each with the key that made it
(`voice_design_service.sweep_designed_voices`), then removes deleted accounts whose voices
and keys are gone (`account_service.finish_account_deletions`).
"""

import asyncio
import logging
from contextlib import suppress

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.account_service import finish_account_deletions
from app.services.voice_design_service import DesignerLookup, sweep_designed_voices

logger = logging.getLogger(__name__)


class VoiceSweeper:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        designer_for: DesignerLookup,
        *,
        interval_seconds: float,
        max_attempts: int,
        candidate_max_age_days: int,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._designer_for = designer_for
        self._interval_seconds = interval_seconds
        self._max_attempts = max_attempts
        self._candidate_max_age_days = candidate_max_age_days
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="voice-sweeper")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def sweep_once(self) -> int:
        deleted = await sweep_designed_voices(
            self._sessionmaker,
            self._designer_for,
            max_attempts=self._max_attempts,
            candidate_max_age_days=self._candidate_max_age_days,
            base_delay_seconds=self._interval_seconds,
        )
        # Deleted accounts are removed once their voices and keys are gone (M22).
        async with self._sessionmaker() as session:
            await finish_account_deletions(session)
            await session.commit()
        return deleted

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.sweep_once()
            except Exception:
                logger.exception("Voice cleanup sweep failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._interval_seconds)
