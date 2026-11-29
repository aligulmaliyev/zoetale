"""Lyria music through the Interactions API (CLAUDE.md §5 "Sound: ambience and music").

`interactions.create(model, input=prompt)` answers with MP3 (44.1 kHz stereo, SynthID
watermark) in `output_audio`. Paid tier only; each generation has a price per clip or song
(GEMINI_PRICES `per_request`). A generation is retried only on 429: after a timeout or a 5xx
it may already have been made (and billed).
"""

import base64
import binascii
import logging
import time

from google import genai
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import CostKind
from app.errors import ProviderPermanentError
from app.providers.base import GeneratedMusic
from app.providers.gemini_client import create_gemini_client, create_interaction
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry

logger = logging.getLogger(__name__)

_RATE_LIMITED_STATUS_CODE = 429
_DEFAULT_MIME_TYPE = "audio/mpeg"


class GeminiMusicProvider:
    def __init__(
        self,
        *,
        client: genai.Client,
        model: str,
        timeout_seconds: float,
        max_attempts: int,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        if not model:
            raise ProviderPermanentError("GEMINI_MUSIC_MODEL is not set.", {"provider": "gemini"})
        self._client = client
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings, api_key: SecretStr) -> "GeminiMusicProvider":
        return cls(
            client=create_gemini_client(api_key),
            model=settings.gemini_music_model,
            timeout_seconds=settings.gemini_music_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
        )

    @property
    def model(self) -> str:
        return self._model

    async def generate(self, *, prompt: str) -> GeneratedMusic:
        logger.debug("Lyria prompt: %s", prompt)
        return await call_with_retry(
            lambda: self._generate_once(prompt),
            operation_name="gemini_music.generate",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
            is_retryable=lambda error: (
                error.details.get("status_code") == _RATE_LIMITED_STATUS_CODE
            ),
        )

    async def _generate_once(self, prompt: str) -> GeneratedMusic:
        started = time.monotonic()
        output = await create_interaction(
            self._client,
            usage_kind=CostKind.music,
            timeout_seconds=self._timeout_seconds,
            model=self._model,
            input=prompt,
        )
        if not output.audio_base64:
            raise ProviderPermanentError(
                "Lyria returned no audio.", {"provider": "gemini", "status": output.status}
            )
        try:
            data = base64.b64decode(output.audio_base64, validate=True)
        except binascii.Error as error:
            raise ProviderPermanentError(
                "Lyria returned invalid audio data.", {"provider": "gemini"}
            ) from error
        logger.info(
            "Lyria call finished: model=%s prompt_chars=%d bytes=%d elapsed_ms=%d",
            self._model,
            len(prompt),
            len(data),
            (time.monotonic() - started) * 1000,
        )
        return GeneratedMusic(
            data=data,
            mime_type=(output.audio_mime_type or _DEFAULT_MIME_TYPE).split(";")[0].strip(),
            model=self._model,
        )
