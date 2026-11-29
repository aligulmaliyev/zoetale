"""An httpx transport stub for the ElevenLabs API (M28; M31b also Sound Effects).

ElevenLabs tests run the real `ElevenLabsTtsProvider` (and `ElevenLabsSfxProvider`) against
`ElevenLabsHttpStub`, so the request, the retry rules, the alignment, and error
classification are exercised without network calls.
"""

import base64
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from app.providers.elevenlabs_sfx import ElevenLabsSfxProvider
from app.providers.elevenlabs_tts import ElevenLabsTtsProvider

Reply = httpx.Response | Callable[[httpx.Request], httpx.Response]
TEST_ELEVENLABS_KEY = "sk_TESTKEY0123456789abcdef0123456789abcdef0123456789"
TEST_VOICE_ID = "TestVoiceElevenLabs1"
TEST_MODEL = "eleven_v3"
TEST_PRICE_USD_PER_1K_CHARS = 0.08
TEST_SFX_MODEL = "eleven_text_to_sound_v3"
TEST_SFX_PRICE_USD_PER_SECOND = 0.002


def alignment(text: str, *, seconds_per_character: float = 0.05) -> dict[str, list[Any]]:
    """A character alignment of `text`, each character `seconds_per_character` long."""
    characters = list(text)
    starts = [round(index * seconds_per_character, 3) for index in range(len(characters))]
    ends = [round((index + 1) * seconds_per_character, 3) for index in range(len(characters))]
    return {
        "characters": characters,
        "character_start_times_seconds": starts,
        "character_end_times_seconds": ends,
    }


def speech(
    audio: bytes = b"ID3fake-mp3", *, aligned: Mapping[str, Sequence[Any]] | None = None
) -> httpx.Response:
    body: dict[str, Any] = {"audio_base64": base64.b64encode(audio).decode()}
    if aligned is not None:
        body["alignment"] = dict(aligned)
        body["normalized_alignment"] = dict(aligned)
    return httpx.Response(200, json=body)


def voices_page(
    items: list[dict[str, Any]], *, next_page_token: str | None = None
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "voices": items,
            "has_more": next_page_token is not None,
            "next_page_token": next_page_token,
        },
    )


def sound(audio: bytes) -> httpx.Response:
    """A Sound Effects answer: the MP3 itself."""
    return httpx.Response(200, content=audio, headers={"content-type": "audio/mpeg"})


def http_status(status_code: int, text: str = "stub error") -> httpx.Response:
    return httpx.Response(status_code, text=text)


def raise_error(error_type: type[httpx.TransportError]) -> Reply:
    def reply(request: httpx.Request) -> httpx.Response:
        raise error_type("stub network error", request=request)

    return reply


@dataclass
class ElevenLabsRequest:
    method: str
    path: str
    params: dict[str, str]
    body: dict[str, Any] | None
    headers: dict[str, str]
    url: str


class ElevenLabsHttpStub:
    """Replies with the queued responses in order and records every request."""

    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.requests: list[ElevenLabsRequest] = []

    def provider(
        self, *, max_attempts: int = 3, api_key: str = TEST_ELEVENLABS_KEY
    ) -> ElevenLabsTtsProvider:
        return ElevenLabsTtsProvider(
            api_key=SecretStr(api_key),
            model=TEST_MODEL,
            timeout_seconds=5,
            max_attempts=max_attempts,
            price_usd_per_1k_chars=TEST_PRICE_USD_PER_1K_CHARS,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(self._handle)),
            retry_base_delay_seconds=0,
        )

    def sfx_provider(
        self, *, max_attempts: int = 3, api_key: str = TEST_ELEVENLABS_KEY
    ) -> ElevenLabsSfxProvider:
        return ElevenLabsSfxProvider(
            api_key=SecretStr(api_key),
            model=TEST_SFX_MODEL,
            timeout_seconds=5,
            max_attempts=max_attempts,
            price_usd_per_second=TEST_SFX_PRICE_USD_PER_SECOND,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(self._handle)),
            retry_base_delay_seconds=0,
        )

    def add(self, *replies: Reply) -> None:
        self._replies.extend(replies)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            ElevenLabsRequest(
                method=request.method,
                path=request.url.path,
                params=dict(request.url.params),
                body=body,
                headers=dict(request.headers),
                url=str(request.url),
            )
        )
        if not self._replies:
            raise AssertionError(f"Unexpected ElevenLabs request: {request.method} {request.url}")
        reply = self._replies.pop(0)
        return reply(request) if callable(reply) else reply
