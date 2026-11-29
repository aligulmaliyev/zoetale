"""Check a user's Gemini key with a free call (listing one model) before it is saved (M22).

The only provider call made while a request waits (CLAUDE.md §16 names the exception): it
is free, has a short timeout (`GEMINI_KEY_VALIDATION_TIMEOUT_SECONDS`), and retries only
transient errors.
"""

import asyncio
import logging
from collections.abc import Callable

from google import genai
from pydantic import SecretStr

from app.errors import ProviderError
from app.providers.gemini_client import create_gemini_client, to_provider_error
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry

logger = logging.getLogger(__name__)

ClientFactory = Callable[[SecretStr], genai.Client]


class GeminiKeyValidator:
    def __init__(
        self,
        *,
        timeout_seconds: float,
        max_attempts: int,
        client_factory: ClientFactory = create_gemini_client,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._client_factory = client_factory
        self._retry_base_delay_seconds = retry_base_delay_seconds

    async def validate(self, api_key: SecretStr) -> None:
        client = self._client_factory(api_key)

        async def attempt() -> None:
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    await client.aio.models.list(config={"page_size": 1})
            except ProviderError:
                raise
            except Exception as error:
                raise to_provider_error(error) from error

        logger.info("Checking a Gemini API key")
        await call_with_retry(
            attempt,
            operation_name="Gemini key check",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )
