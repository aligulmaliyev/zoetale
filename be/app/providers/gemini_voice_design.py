"""Gemini Voice Design: create and delete stored voices (`client.aio.voices`).

The one call that stores something on Google's side (`store=True`, required for prompted
voices): every voice created here is recorded in `designed_voices` by the caller and
deleted once no character uses it (`voice_design_service`).
"""

import asyncio
import logging
from typing import Any

from google import genai
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import CostKind
from app.errors import ProviderError, ProviderPermanentError, ProviderTransientError
from app.providers.gemini_client import create_gemini_client, to_provider_error
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry
from app.providers.usage import Usage, report_usage

logger = logging.getLogger(__name__)

_RATE_LIMITED_STATUS_CODE = 429
_NOT_FOUND_STATUS_CODE = 404


class GeminiVoiceDesigner:
    def __init__(
        self,
        client: genai.Client,
        *,
        timeout_seconds: float,
        max_attempts: int,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings, api_key: SecretStr) -> "GeminiVoiceDesigner":
        return cls(
            create_gemini_client(api_key),
            timeout_seconds=settings.gemini_voice_design_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
        )

    async def create_voice(self, *, prompt: str) -> str:
        """Retried only when rate limited (429): then no voice was created. A timeout or a
        server error may have created one on Google that we would lose track of, so those
        fail at once and the user designs again."""

        async def attempt() -> str:
            try:
                return await self._create_once(prompt)
            except ProviderTransientError as error:
                if error.details.get("status_code") == _RATE_LIMITED_STATUS_CODE:
                    raise
                raise ProviderPermanentError(error.message, error.details) from error

        return await call_with_retry(
            attempt,
            operation_name="Gemini voice design",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def _create_once(self, prompt: str) -> str:
        logger.info("Designing a voice (prompt: %d chars)", len(prompt))
        voice = await self._call(
            self._client.aio.voices.create(
                voice={"type": "prompted", "prompted": {"input": prompt}},
                store=True,
                timeout=self._timeout_seconds,
            )
        )
        voice_id = getattr(voice, "id", None)
        if not isinstance(voice_id, str) or not voice_id:
            raise ProviderPermanentError(
                "Gemini returned a designed voice without an ID.", {"provider": "gemini"}
            )
        # No published price yet: recorded in the ledger with its units only.
        report_usage(
            Usage(
                kind=CostKind.voice_design,
                provider="gemini",
                model="voice-design",
                units={"voices": 1},
            )
        )
        return voice_id

    async def delete_voice(self, voice_id: str) -> None:
        async def attempt() -> None:
            try:
                # The bare ID: the SDK builds `/voices/{id}` itself. Its docstring's
                # `voices/{id}` would request `/voices/voices/{id}` and get a 404, which
                # counts as deleted while the voice stays on Google.
                await self._call(
                    self._client.aio.voices.delete(voice_id, timeout=self._timeout_seconds)
                )
            except ProviderError as error:
                if error.details.get("status_code") == _NOT_FOUND_STATUS_CODE:
                    logger.info("Voice %s was already gone on Google", voice_id)
                    return
                raise

        await call_with_retry(
            attempt,
            operation_name="Gemini voice deletion",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def has_voice(self, voice_id: str) -> bool:
        async def attempt() -> bool:
            try:
                await self._call(
                    self._client.aio.voices.get(voice_id, timeout=self._timeout_seconds)
                )
            except ProviderError as error:
                if error.details.get("status_code") == _NOT_FOUND_STATUS_CODE:
                    return False
                raise
            return True

        return await call_with_retry(
            attempt,
            operation_name="Gemini voice lookup",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def _call(self, request: Any) -> Any:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await request
        except Exception as error:
            raise to_provider_error(error) from error


class UnavailableVoiceDesigner:
    """Stands in when Voice Design is not configured; every call fails permanently."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def create_voice(self, *, prompt: str) -> str:
        raise self._error()

    async def delete_voice(self, voice_id: str) -> None:
        raise self._error()

    async def has_voice(self, voice_id: str) -> bool:
        raise self._error()

    def _error(self) -> ProviderPermanentError:
        return ProviderPermanentError(
            f"Voice Design is not available: {self.reason}", {"provider": "gemini"}
        )
