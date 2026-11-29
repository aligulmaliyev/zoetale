"""ElevenLabs Sound Effects as a clip's sound (M31b, `plans/milestones/M31/M31b-decisions.md`): a
platform
engine paid with the platform's `ELEVENLABS_API_KEY`, whose paid-plan output may be used
commercially inside a video (not resold as a standalone sound).

Plain HTTP with `httpx`, as the ElevenLabs voices (`elevenlabs_tts.py`):
`POST /v1/sound-generation` with the scene's sound description, the clip's length (at most
`SFX_MAX_SECONDS`; a longer clip gets a seamless loop of that length, repeated by the job),
and the model; the answer is the MP3 itself. The sound is made inside `start`, which keeps
it in memory until it is downloaded (as the placeholder does); after a restart the
operation is gone and fails, and the job never starts a second generation.

Paid work is started once: retried only when rate limited (429) or when nothing reached
ElevenLabs (a connection error); a read timeout or a 5xx may already have been billed.
"""

import logging
import math
import time
import uuid
from decimal import Decimal
from typing import Any

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import AmbienceProviderName, CostKind
from app.errors import ProviderPermanentError
from app.providers.base import (
    AmbienceRequest,
    ComputeUsage,
    GeneratedAmbience,
    VideoPollResult,
)
from app.providers.elevenlabs_tts import (
    ELEVENLABS_API_BASE_URL,
    OUTPUT_FORMAT,
    PROVIDER,
    http_error,
    is_safe_to_retry,
    network_error,
)
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry
from app.providers.usage import Usage, report_usage
from app.security.redaction import register_secret

logger = logging.getLogger(__name__)

# One generation lasts 0.5 to 30 s (API reference, verified 2026-11-18).
SFX_MIN_SECONDS = Decimal("0.5")
SFX_MAX_SECONDS = Decimal(30)
# Clips longer than this get no sound (a loop could fill any length; this keeps the
# ffmpeg work of one job small). No clip the app makes comes close.
SFX_MAX_CLIP_MS = 10 * 60 * 1000
_TENTH = Decimal("0.1")
_LOST_MESSAGE = "The sound was lost when the app restarted; generate it again."


def requested_seconds(clip_ms: int) -> Decimal:
    """The length asked of ElevenLabs for a clip (pure): the clip's, rounded up to a tenth
    of a second, between 0.5 and 30 s."""
    tenths = Decimal(math.ceil(max(clip_ms, 0) / 100)) * _TENTH
    return min(max(tenths, SFX_MIN_SECONDS), SFX_MAX_SECONDS)


def is_looped(clip_ms: int) -> bool:
    """A clip longer than one generation gets a seamless loop, repeated (pure)."""
    return clip_ms > SFX_MAX_SECONDS * 1000


def sfx_cost_usd(clip_ms: int, price_usd_per_second: Decimal) -> Decimal:
    """What the sound of a clip costs (pure): the seconds requested times the price."""
    return (requested_seconds(clip_ms) * price_usd_per_second).quantize(Decimal("0.000001"))


def sfx_prompt(description: str, negative: str) -> str:
    """The text sent (pure): the place's sounds, then that it is a background without
    speech or music (the API has no negative prompt)."""
    sounds = description.strip().rstrip(".")
    return f"{sounds}. Ambient background sound only, with no {negative}."


def sfx_body(*, text: str, clip_ms: int, model: str) -> dict[str, Any]:
    """The request body (pure)."""
    return {
        "text": text,
        "duration_seconds": float(requested_seconds(clip_ms)),
        "loop": is_looped(clip_ms),
        "model_id": model,
    }


class ElevenLabsSfxProvider:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        timeout_seconds: float,
        max_attempts: int,
        price_usd_per_second: float,
        base_url: str = ELEVENLABS_API_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        if not api_key.get_secret_value():
            raise ProviderPermanentError("ELEVENLABS_API_KEY is not set.", {"provider": PROVIDER})
        if not model:
            raise ProviderPermanentError("ELEVENLABS_SFX_MODEL is not set.", {"provider": PROVIDER})
        # Masked in every log line and error, even one that quotes it back.
        register_secret(api_key.get_secret_value())
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._price_usd_per_second = Decimal(str(price_usd_per_second))
        self._base_url = base_url.rstrip("/")
        self._http = http_client
        self._retry_base_delay_seconds = retry_base_delay_seconds
        self._finished: dict[str, GeneratedAmbience] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> "ElevenLabsSfxProvider":
        return cls(
            api_key=settings.elevenlabs_api_key,
            model=settings.elevenlabs_sfx_model,
            timeout_seconds=settings.elevenlabs_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
            price_usd_per_second=settings.elevenlabs_sfx_price_usd_per_second,
        )

    @property
    def name(self) -> AmbienceProviderName:
        return AmbienceProviderName.elevenlabs_sfx

    @property
    def model(self) -> str:
        return self._model

    async def start(self, request: AmbienceRequest) -> str:
        if not request.prompt.strip():
            raise ProviderPermanentError(
                "The scene has no sound description to make a sound from.",
                {"provider": PROVIDER, "nothing_started": True},
            )
        body = sfx_body(
            text=sfx_prompt(request.prompt, request.negative_prompt),
            clip_ms=request.duration_ms,
            model=self._model,
        )
        logger.debug("ElevenLabs sound text: %s", body["text"])
        started = time.monotonic()
        audio = await call_with_retry(
            lambda: self._request(body),
            operation_name="ElevenLabs sound generation",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
            is_retryable=is_safe_to_retry,
        )
        seconds = requested_seconds(request.duration_ms)
        # Billed per second requested once the sound is made.
        report_usage(
            Usage(
                kind=CostKind.ambience,
                provider=PROVIDER,
                model=self._model,
                units={"duration_ms": int(seconds * 1000)},
                cost_usd=sfx_cost_usd(request.duration_ms, self._price_usd_per_second),
            )
        )
        name = f"elevenlabs:sfx:{uuid.uuid4()}"
        self._finished[name] = GeneratedAmbience(
            data=audio, mime_type="audio/mpeg", is_looped=bool(body["loop"])
        )
        logger.info(
            "ElevenLabs sound finished: model=%s seconds=%s loop=%s bytes=%d elapsed_ms=%d",
            self._model,
            seconds,
            body["loop"],
            len(audio),
            (time.monotonic() - started) * 1000,
        )
        return name

    async def poll(self, operation_name: str) -> VideoPollResult:
        if operation_name in self._finished:
            return VideoPollResult("done")
        return VideoPollResult("failed", _LOST_MESSAGE)

    async def download(self, operation_name: str) -> GeneratedAmbience:
        sound = self._finished.pop(operation_name, None)
        if sound is None:
            raise ProviderPermanentError(_LOST_MESSAGE, {"provider": PROVIDER})
        return sound

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        self._finished.pop(operation_name, None)
        return None

    async def _request(self, body: dict[str, Any]) -> bytes:
        client = self._http or httpx.AsyncClient()
        try:
            response = await client.post(
                f"{self._base_url}/v1/sound-generation",
                params={"output_format": OUTPUT_FORMAT},
                json=body,
                headers={"xi-api-key": self._api_key.get_secret_value()},
                timeout=self._timeout_seconds,
            )
        except httpx.HTTPError as error:
            raise network_error(error) from None
        finally:
            if self._http is None:
                await client.aclose()
        if not response.is_success:
            raise http_error(response.status_code, response.text)
        if not response.content:
            raise ProviderPermanentError("ElevenLabs returned no sound.", {"provider": PROVIDER})
        return response.content
