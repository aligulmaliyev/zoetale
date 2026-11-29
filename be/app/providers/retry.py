import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from app.errors import ProviderTransientError

logger = logging.getLogger(__name__)

DEFAULT_BASE_DELAY_SECONDS = 1.0
DEFAULT_MAX_DELAY_SECONDS = 30.0


def backoff_delay_seconds(
    attempt: int,
    *,
    base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    max_delay_seconds: float = DEFAULT_MAX_DELAY_SECONDS,
) -> float:
    """Exponential delay before retry number `attempt` (1-based), capped, without jitter."""
    return float(min(max_delay_seconds, base_delay_seconds * 2 ** (attempt - 1)))


async def call_with_retry[T](
    operation: Callable[[], Awaitable[T]],
    *,
    operation_name: str,
    max_attempts: int,
    base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    max_delay_seconds: float = DEFAULT_MAX_DELAY_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    is_retryable: Callable[[ProviderTransientError], bool] = lambda _error: True,
) -> T:
    """Run `operation`, retrying only `ProviderTransientError` with exponential backoff.

    Any other exception (including permanent and validation errors) propagates immediately,
    and so does a transient error `is_retryable` rejects (e.g. a paid call that may already
    have started work on a timeout).
    """
    attempt = 1
    while True:
        try:
            return await operation()
        except ProviderTransientError as error:
            if attempt >= max_attempts or not is_retryable(error):
                logger.warning(
                    "%s failed after %d attempts: %s", operation_name, attempt, error.message
                )
                raise
            delay = backoff_delay_seconds(
                attempt,
                base_delay_seconds=base_delay_seconds,
                max_delay_seconds=max_delay_seconds,
            )
            # Jitter spreads retries from concurrent jobs; not security-sensitive.
            delay *= random.uniform(0.5, 1.0)  # noqa: S311
            logger.warning(
                "%s attempt %d/%d failed, retrying in %.1fs: %s",
                operation_name,
                attempt,
                max_attempts,
                delay,
                error.message,
            )
            await sleep(delay)
            attempt += 1
