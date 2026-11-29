"""Gemini TTS through the Interactions API.

Gemini returns WAV (24 kHz, mono, 16-bit PCM) and no timing data. The WAV is converted to
MP3 so storage and rendering never depend on the engine, and subtitles are built by
sharing the measured duration across the narration's sentences.
"""

import base64
import binascii
import io
import logging
import re
import time
import wave
from typing import Any

from google import genai
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import CostKind
from app.errors import ProviderPermanentError, ProviderTransientError
from app.media.ffmpeg import build_wav_to_mp3_arguments, run_ffmpeg_to_file
from app.media.subtitles import build_proportional_srt
from app.providers.base import SynthesizedAudio, Voice
from app.providers.gemini_client import (
    InteractionOutput,
    create_gemini_client,
    create_interaction,
)
from app.providers.gemini_voices import is_gemini_voice_id, prebuilt_voices
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry

logger = logging.getLogger(__name__)

MP3_CONVERSION_TIMEOUT_SECONDS = 60.0
# Headerless PCM (`audio/l16`, `audio/pcm`) is 16-bit mono; the rate comes from the mime type.
_PCM_MIME_TYPES = frozenset({"audio/l16", "audio/pcm"})
_PCM_DEFAULT_SAMPLE_RATE_HZ = 24_000
_PCM_SAMPLE_WIDTH_BYTES = 2
_RATE_PARAMETER = re.compile(r"rate=(\d+)")


def build_tts_request(*, model: str, text: str, voice: str, style: str | None) -> dict[str, Any]:
    """Interactions request body (without `store`): the verbatim text, the optional delivery
    style as a `speech_metadata` annotation, and the voice."""
    content: dict[str, Any] = {"type": "text", "text": text}
    if style and style.strip():
        content["annotations"] = [{"type": "speech_metadata", "style": style.strip()}]
    return {
        "model": model,
        "input": [{"type": "user_input", "content": [content]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }


def wav_duration_ms(wav_bytes: bytes) -> int:
    with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
        return round(reader.getnframes() * 1000 / reader.getframerate())


async def wav_to_mp3(wav_bytes: bytes) -> bytes:
    """The WAV as MP3 with its length header (written to a file, not a pipe), so the file
    plays and probes exactly as long as the WAV."""
    return await run_ffmpeg_to_file(
        build_wav_to_mp3_arguments,
        file_name="speech.mp3",
        timeout_seconds=MP3_CONVERSION_TIMEOUT_SECONDS,
        input_bytes=wav_bytes,
    )


def pcm_to_wav(pcm_bytes: bytes, *, sample_rate_hz: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(_PCM_SAMPLE_WIDTH_BYTES)
        writer.setframerate(sample_rate_hz)
        writer.writeframes(pcm_bytes)
    return buffer.getvalue()


class GeminiTtsProvider:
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
            raise ProviderPermanentError("GEMINI_TTS_MODEL is not set.", {"provider": "gemini"})
        self._client = client
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings, api_key: SecretStr) -> "GeminiTtsProvider":
        return cls(
            client=create_gemini_client(api_key),
            model=settings.gemini_tts_model,
            timeout_seconds=settings.gemini_tts_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
        )

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        logger.debug("Gemini TTS text: %s style: %s", text, style)
        wav_bytes = await call_with_retry(
            lambda: self._request_wav(text, voice, style),
            operation_name="gemini_tts.synthesize",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )
        duration_ms = wav_duration_ms(wav_bytes)
        return SynthesizedAudio(
            audio_mp3=await wav_to_mp3(wav_bytes),
            subtitles_srt=build_proportional_srt(text, duration_ms),
            duration_ms=duration_ms,
        )

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        return prebuilt_voices(language)

    def is_valid_voice(self, voice: str) -> bool:
        return is_gemini_voice_id(voice)

    async def _request_wav(self, text: str, voice: str, style: str | None) -> bytes:
        started = time.monotonic()
        output = await create_interaction(
            self._client,
            usage_kind=CostKind.tts,
            timeout_seconds=self._timeout_seconds,
            **build_tts_request(model=self._model, text=text, voice=voice, style=style),
        )
        wav_bytes = _decode_output_audio(output)
        logger.info(
            "Gemini TTS call finished: model=%s voice=%s text_chars=%d has_style=%s "
            "bytes=%d elapsed_ms=%d",
            self._model,
            voice,
            len(text),
            bool(style and style.strip()),
            len(wav_bytes),
            (time.monotonic() - started) * 1000,
        )
        return wav_bytes


def _decode_output_audio(output: InteractionOutput) -> bytes:
    if not output.audio_base64:
        if output.text:
            # A known TTS model issue: it sometimes answers with text; a retry usually works.
            raise ProviderTransientError(
                "Gemini TTS returned text instead of audio.",
                {"provider": "gemini", "status": output.status},
            )
        raise ProviderPermanentError(
            "Gemini TTS returned no audio.", {"provider": "gemini", "status": output.status}
        )
    try:
        data = base64.b64decode(output.audio_base64, validate=True)
    except binascii.Error as error:
        raise ProviderPermanentError(
            "Gemini TTS returned invalid audio data.", {"provider": "gemini"}
        ) from error
    mime_type = (output.audio_mime_type or "audio/wav").lower()
    if mime_type.split(";")[0].strip() in _PCM_MIME_TYPES:
        rate = _RATE_PARAMETER.search(mime_type)
        data = pcm_to_wav(
            data, sample_rate_hz=int(rate.group(1)) if rate else _PCM_DEFAULT_SAMPLE_RATE_HZ
        )
    try:
        if wav_duration_ms(data) <= 0:
            raise ProviderPermanentError("Gemini TTS returned empty audio.", {"provider": "gemini"})
    except (wave.Error, EOFError, ZeroDivisionError) as error:
        raise ProviderPermanentError(
            f"Gemini TTS returned unreadable audio ({mime_type}).", {"provider": "gemini"}
        ) from error
    return data
