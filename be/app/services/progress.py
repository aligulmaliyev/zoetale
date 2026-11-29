"""Throttled progress reporting, so a long job does not write to the database on every frame."""

import time
from collections.abc import Awaitable, Callable

PROGRESS_MIN_INTERVAL_SECONDS = 1.0
PERCENT_COMPLETE = 100


class ProgressThrottle:
    """Forwards a percentage to `report` only when it grew and enough time has passed.

    The first value and 100 % are always forwarded; lower or repeated values never are.
    """

    def __init__(
        self,
        report: Callable[[int], Awaitable[None]],
        *,
        min_interval_seconds: float = PROGRESS_MIN_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._report = report
        self._min_interval_seconds = min_interval_seconds
        self._clock = clock
        self._last_percent: int | None = None
        self._last_reported_at: float | None = None

    async def update(self, percent: int) -> None:
        percent = max(0, min(PERCENT_COMPLETE, percent))
        if self._last_percent is not None and percent <= self._last_percent:
            return
        now = self._clock()
        if (
            percent < PERCENT_COMPLETE
            and self._last_reported_at is not None
            and now - self._last_reported_at < self._min_interval_seconds
        ):
            return
        self._last_percent = percent
        self._last_reported_at = now
        await self._report(percent)
