"""M50: the shared rate limit and the retries around one `EmailSender` (the
`MailDispatcher`: a token bucket, then retries at 1 s, 2 s, 4 s for transient errors).

Every retry sends the same idempotency key, so whatever is retried, Resend sends the email
once. A permanent error is raised at once; `EmailAlreadySent` is a success for the caller.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

from app.errors import ProviderTransientError
from app.providers.base import EmailSender, OutgoingEmail

RETRY_DELAYS_SECONDS = (1.0, 2.0, 4.0)
# The longest `retry-after` honoured before giving up on this attempt.
MAX_RETRY_AFTER_SECONDS = 30.0

Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


class TokenBucket:
    """At most `rate_per_second` takes a second, bursts up to the same number."""

    def __init__(
        self,
        rate_per_second: float,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._rate = rate_per_second
        self._capacity = max(1.0, rate_per_second)
        self._tokens = self._capacity
        self._clock = clock
        self._sleep = sleep
        self._updated = clock()
        self._lock = asyncio.Lock()

    async def take(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                self._tokens = min(
                    self._capacity, self._tokens + (now - self._updated) * self._rate
                )
                self._updated = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                await self._sleep((1 - self._tokens) / self._rate)


class EmailDispatcher:
    def __init__(
        self,
        sender: EmailSender,
        *,
        rate_per_second: float,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.sender = sender
        self._bucket = TokenBucket(rate_per_second, sleep=sleep)
        self._sleep = sleep

    @property
    def name(self) -> str:
        return self.sender.name

    async def send(self, email: OutgoingEmail) -> str:
        """The provider's message id; raises the last error after the retries."""
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            await self._bucket.take()
            try:
                return await self.sender.send(email)
            except ProviderTransientError as error:
                if attempt == len(RETRY_DELAYS_SECONDS):
                    raise
                delay = RETRY_DELAYS_SECONDS[attempt]
                retry_after = error.details.get("retry_after_seconds")
                if isinstance(retry_after, int | float) and retry_after > delay:
                    delay = min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
                await self._sleep(delay)
        raise AssertionError("unreachable")
