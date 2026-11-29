"""An httpx transport stub for the Gemini Interactions API.

Provider tests run the real google-genai SDK against this stub, so request building,
response parsing, and error classification are exercised without network calls.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx
from google import genai
from pydantic import SecretStr

from app.providers.gemini_client import create_gemini_client

Reply = httpx.Response | Callable[[httpx.Request], httpx.Response]


def text_interaction(text: str) -> httpx.Response:
    return _interaction([{"type": "text", "text": text}])


def image_interaction(image_base64: str, mime_type: str = "image/jpeg") -> httpx.Response:
    return _interaction([{"type": "image", "data": image_base64, "mime_type": mime_type}])


def audio_interaction(audio_base64: str, mime_type: str = "audio/wav") -> httpx.Response:
    return _interaction([{"type": "audio", "data": audio_base64, "mime_type": mime_type}])


def error_response(status_code: int, message: str | None = None) -> httpx.Response:
    body = {"error": {"code": status_code, "message": message or f"stub error {status_code}"}}
    return httpx.Response(status_code, json=body)


def raise_error(error_type: type[httpx.TransportError]) -> Reply:
    def reply(request: httpx.Request) -> httpx.Response:
        raise error_type("stub network error", request=request)

    return reply


def _interaction(content: list[dict[str, Any]]) -> httpx.Response:
    body = {
        "id": "stub-interaction",
        "status": "completed",
        "steps": [{"type": "model_output", "content": content}],
    }
    return httpx.Response(200, json=body)


def voice_response(voice_id: str, prompt: str = "A voice.") -> httpx.Response:
    """A stored prompted voice, as `voices.create` returns it."""
    body = {"type": "prompted", "id": voice_id, "prompted": {"input": prompt}}
    return httpx.Response(200, json=body)


def empty_response() -> httpx.Response:
    return httpx.Response(200, json={})


class GeminiHttpStub:
    """Replies with the queued responses in order and records every request."""

    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.request_bodies: list[dict[str, Any]] = []
        # (method, path) of every request, e.g. ("DELETE", "/v1beta/voices/voice_1").
        self.requests: list[tuple[str, str]] = []

    def client(self) -> genai.Client:
        transport = httpx.MockTransport(self._handle)
        return create_gemini_client(
            SecretStr("test-key"), httpx_async_client=httpx.AsyncClient(transport=transport)
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        if request.content:
            self.request_bodies.append(json.loads(request.content))
        if not self._replies:
            raise AssertionError("GeminiHttpStub received more requests than queued replies")
        reply = self._replies.pop(0)
        return reply if isinstance(reply, httpx.Response) else reply(request)
