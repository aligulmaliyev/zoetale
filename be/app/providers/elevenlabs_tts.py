"""ElevenLabs TTS (M28): a platform engine paid with the platform's `ELEVENLABS_API_KEY`.

Plain HTTP with `httpx` (no SDK). Speech comes from
`POST /v1/text-to-speech/{voice_id}/with-timestamps` as MP3 (`mp3_44100_128`, stored as is)
with a character alignment, from which the exact sentence SRT and the word timings are
built (`media/subtitles.py`). A style reaches the model as audio tags (`audio_tags.py`).
Voices are the platform account's (`GET /v2/voices`).

Paid work is started once: speaking is retried only when rate limited (429) or when nothing
reached ElevenLabs (a connection error); a read timeout or a 5xx may already have been
billed, so it fails the job. Listing voices is free and retried on every transient error.
"""

import asyncio
import base64
import binascii
import json
import logging
import re
import tempfile
import time
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import CostKind
from app.errors import ProviderError, ProviderPermanentError, ProviderTransientError
from app.media.probe import probe_duration_ms
from app.media.subtitles import (
    TimedWord,
    build_proportional_srt,
    build_timed_srt,
    words_from_alignment,
)
from app.providers.audio_tags import tagged_text
from app.providers.base import SynthesizedAudio, Voice
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry
from app.providers.usage import Usage, report_usage
from app.security.redaction import redact, register_secret

logger = logging.getLogger(__name__)

ELEVENLABS_API_BASE_URL = "https://api.elevenlabs.io"
OUTPUT_FORMAT = "mp3_44100_128"
PROVIDER = "elevenlabs"
# ElevenLabs voice IDs: 20 letters and digits (e.g. `21m00Tcm4TlvDq8ikWAM`).
VOICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9]{20}$")
VOICES_PAGE_SIZE = 100
MAX_VOICE_PAGES = 10
_RATE_LIMITED_STATUS_CODE = 429
_TRANSIENT_STATUS_CODES = frozenset({408, 429})
_MAX_ERROR_MESSAGE_CHARS = 300
# Set on errors raised before the request reached ElevenLabs: nothing can have been billed.
NOTHING_SENT_DETAIL = "is_nothing_sent"


def is_elevenlabs_voice_id(voice: str) -> bool:
    return bool(VOICE_ID_PATTERN.match(voice))


def character_cost_usd(characters: int, price_usd_per_1k_chars: float) -> Decimal:
    """What `characters` cost at the configured price (pure)."""
    return (Decimal(characters) * Decimal(str(price_usd_per_1k_chars)) / 1000).quantize(
        Decimal("0.000001")
    )


def speech_body(*, text: str, model: str) -> dict[str, Any]:
    """The request body (pure): the tagged text and the model; each voice keeps its own
    settings, and the model detects the language."""
    return {"text": text, "model_id": model}


def voice_from_api(item: dict[str, Any], language: str | None) -> Voice | None:
    """A `/v2/voices` entry as a `Voice` (pure); None when it has no usable ID."""
    voice_id = item.get("voice_id")
    if not isinstance(voice_id, str) or not is_elevenlabs_voice_id(voice_id):
        return None
    raw_labels = item.get("labels")
    labels: dict[str, Any] = raw_labels if isinstance(raw_labels, dict) else {}
    primary = (language or "").split("-")[0].lower()
    verified = [
        entry
        for entry in item.get("verified_languages") or []
        if isinstance(entry, dict) and str(entry.get("language", "")).lower() == primary
    ]
    match: dict[str, Any] = verified[0] if verified else {}
    locale = str(match.get("locale") or match.get("language") or "")
    descriptive = [
        str(labels[key])
        for key in ("age", "accent", "descriptive", "use_case")
        if isinstance(labels.get(key), str) and labels[key]
    ]
    description = str(item.get("description") or "").strip()
    gender = labels.get("gender")
    preview = match.get("preview_url") or item.get("preview_url")
    is_https = isinstance(preview, str) and preview.startswith("https://")
    return Voice(
        short_name=voice_id,
        locale=locale,
        gender=str(gender).lower() if isinstance(gender, str) and gender else None,
        friendly_name=str(item.get("name") or voice_id),
        description="; ".join(part for part in [", ".join(descriptive), description] if part),
        preview_url=str(preview) if is_https else None,
    )


def order_for_language(voices: list[Voice]) -> list[Voice]:
    """Voices verified for the asked language first, each group by name (pure)."""
    return sorted(voices, key=lambda voice: (not voice.locale, voice.friendly_name.lower()))


class ElevenLabsTtsProvider:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        timeout_seconds: float,
        max_attempts: int,
        price_usd_per_1k_chars: float,
        base_url: str = ELEVENLABS_API_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        if not api_key.get_secret_value():
            raise ProviderPermanentError("ELEVENLABS_API_KEY is not set.", {"provider": PROVIDER})
        if not model:
            raise ProviderPermanentError("ELEVENLABS_TTS_MODEL is not set.", {"provider": PROVIDER})
        # Masked in every log line and error, even one that quotes it back.
        register_secret(api_key.get_secret_value())
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._price_usd_per_1k_chars = price_usd_per_1k_chars
        self._base_url = base_url.rstrip("/")
        self._http = http_client
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> "ElevenLabsTtsProvider":
        return cls(
            api_key=settings.elevenlabs_api_key,
            model=settings.elevenlabs_tts_model,
            timeout_seconds=settings.elevenlabs_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
            price_usd_per_1k_chars=settings.elevenlabs_price_usd_per_1k_chars,
        )

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        sent = tagged_text(text, style)
        logger.debug("ElevenLabs TTS text: %s", sent)
        started = time.monotonic()
        body = await call_with_retry(
            lambda: self._request(
                "POST",
                f"/v1/text-to-speech/{voice}/with-timestamps",
                params={"output_format": OUTPUT_FORMAT},
                json=speech_body(text=sent, model=self._model),
            ),
            operation_name="ElevenLabs text-to-speech",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
            is_retryable=is_safe_to_retry,
        )
        audio = _decode_audio(body)
        # ElevenLabs bills the characters sent, tags included.
        report_usage(
            Usage(
                kind=CostKind.tts,
                provider=PROVIDER,
                model=self._model,
                units={"characters": len(sent)},
                cost_usd=character_cost_usd(len(sent), self._price_usd_per_1k_chars),
            )
        )
        words = _alignment_words(body)
        srt = build_timed_srt(text, words) if words else None
        if srt is None:
            # The words did not line up with the text: sentence times estimated, no words.
            duration_ms = _alignment_end_ms(body) or await _mp3_duration_ms(audio)
            srt = build_proportional_srt(text, duration_ms)
            words = []
        logger.info(
            "ElevenLabs TTS call finished: model=%s voice=%s characters=%d has_tags=%s "
            "bytes=%d word_times=%s elapsed_ms=%d",
            self._model,
            voice,
            len(sent),
            sent != text,
            len(audio),
            bool(words),
            (time.monotonic() - started) * 1000,
        )
        return SynthesizedAudio(
            audio_mp3=audio, subtitles_srt=srt, words=tuple(words) if words else None
        )

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        """Every voice of the platform account (pages of 100, at most 10 pages)."""
        voices: list[Voice] = []
        token: str | None = None
        for _ in range(MAX_VOICE_PAGES):
            params: dict[str, str | int] = {"page_size": VOICES_PAGE_SIZE}
            if token:
                params["next_page_token"] = token
            body = await call_with_retry(
                partial(self._request, "GET", "/v2/voices", params=params),
                operation_name="ElevenLabs voices",
                max_attempts=self._max_attempts,
                base_delay_seconds=self._retry_base_delay_seconds,
            )
            items = body.get("voices") if isinstance(body, dict) else None
            for item in items if isinstance(items, list) else []:
                voice = voice_from_api(item, language) if isinstance(item, dict) else None
                if voice is not None:
                    voices.append(voice)
            token = body.get("next_page_token") if isinstance(body, dict) else None
            if not (isinstance(body, dict) and body.get("has_more") and token):
                break
        return order_for_language(voices)

    def is_valid_voice(self, voice: str) -> bool:
        return is_elevenlabs_voice_id(voice)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        client = self._http or httpx.AsyncClient()
        try:
            response = await client.request(
                method,
                f"{self._base_url}{path}",
                params=params,
                json=json,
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
        try:
            return response.json()
        except ValueError:
            raise ProviderPermanentError(
                "ElevenLabs answered with something that is not JSON.", {"provider": PROVIDER}
            ) from None


def is_safe_to_retry(error: ProviderTransientError) -> bool:
    """Rate limited, or nothing reached ElevenLabs: retrying cannot bill twice."""
    return (
        error.details.get("status_code") == _RATE_LIMITED_STATUS_CODE
        or error.details.get(NOTHING_SENT_DETAIL) is True
    )


def http_error(status_code: int, text: str) -> ProviderError:
    """408, 429, and 5xx are transient; other 4xx permanent (nothing was made)."""
    detail = redact(error_detail(text))[:_MAX_ERROR_MESSAGE_CHARS]
    message = f"ElevenLabs HTTP {status_code}: {detail}"
    details: dict[str, object] = {"provider": PROVIDER, "status_code": status_code}
    if status_code in _TRANSIENT_STATUS_CODES or status_code >= 500:
        return ProviderTransientError(message, details)
    return ProviderPermanentError(message, details)


def error_detail(text: str) -> str:
    """ElevenLabs' own message from an error body (`detail` as an object or a list)."""
    try:
        body = json.loads(text)
    except ValueError:
        return text
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict) and detail.get("message"):
        return str(detail["message"])
    if isinstance(detail, list):
        return (
            "; ".join(
                str(item.get("msg"))
                for item in detail
                if isinstance(item, dict) and item.get("msg")
            )
            or text
        )
    if isinstance(detail, str):
        return detail
    return text


def network_error(error: httpx.HTTPError) -> ProviderTransientError:
    """A connection that never opened sent nothing (safe to retry); any other network error
    or timeout may have reached ElevenLabs."""
    details: dict[str, object] = {"provider": PROVIDER}
    if isinstance(error, httpx.ConnectError | httpx.ConnectTimeout):
        details[NOTHING_SENT_DETAIL] = True
    return ProviderTransientError(f"ElevenLabs network error: {type(error).__name__}", details)


def _decode_audio(body: Any) -> bytes:
    raw = body.get("audio_base64") if isinstance(body, dict) else None
    if not isinstance(raw, str) or not raw:
        raise ProviderPermanentError("ElevenLabs returned no audio.", {"provider": PROVIDER})
    try:
        audio = base64.b64decode(raw, validate=True)
    except binascii.Error:
        raise ProviderPermanentError(
            "ElevenLabs returned invalid audio data.", {"provider": PROVIDER}
        ) from None
    if not audio:
        raise ProviderPermanentError("ElevenLabs returned empty audio.", {"provider": PROVIDER})
    return audio


def _alignment(body: Any) -> dict[str, Any] | None:
    alignment = body.get("alignment") if isinstance(body, dict) else None
    return alignment if isinstance(alignment, dict) else None


def _alignment_words(body: Any) -> list[TimedWord]:
    alignment = _alignment(body)
    if alignment is None:
        return []
    characters = alignment.get("characters")
    starts = alignment.get("character_start_times_seconds")
    ends = alignment.get("character_end_times_seconds")
    if not (isinstance(characters, list) and isinstance(starts, list) and isinstance(ends, list)):
        return []
    try:
        return words_from_alignment(
            [str(item) for item in characters],
            [float(item) for item in starts],
            [float(item) for item in ends],
        )
    except (TypeError, ValueError):
        return []


def _alignment_end_ms(body: Any) -> int:
    alignment = _alignment(body)
    ends = alignment.get("character_end_times_seconds") if alignment is not None else None
    try:
        return round(max(float(item) for item in ends) * 1000) if ends else 0
    except (TypeError, ValueError):
        return 0


async def _mp3_duration_ms(audio: bytes) -> int:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "speech.mp3"
        await asyncio.to_thread(path.write_bytes, audio)
        return await probe_duration_ms(path)
