"""Gemini Voice Design against the HTTP stub: request shape, retries, and deletion."""

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.errors import ProviderPermanentError, ProviderTransientError
from app.providers.factory import create_voice_designer
from app.providers.gemini_voice_design import GeminiVoiceDesigner, UnavailableVoiceDesigner
from tests.fakes.gemini_http import (
    GeminiHttpStub,
    empty_response,
    error_response,
    raise_error,
    voice_response,
)


def _designer(stub: GeminiHttpStub, max_attempts: int = 3) -> GeminiVoiceDesigner:
    return GeminiVoiceDesigner(
        stub.client(), timeout_seconds=5, max_attempts=max_attempts, retry_base_delay_seconds=0
    )


async def test_creates_a_stored_prompted_voice() -> None:
    stub = GeminiHttpStub(voice_response("voice_abc"))

    voice_id = await _designer(stub).create_voice(prompt="A calm old otter.")

    assert voice_id == "voice_abc"
    assert stub.requests == [("POST", "/v1beta/voices")]
    assert stub.request_bodies == [
        {"voice": {"type": "prompted", "prompted": {"input": "A calm old otter."}}, "store": True}
    ]


async def test_create_is_retried_when_rate_limited() -> None:
    stub = GeminiHttpStub(error_response(429), voice_response("voice_abc"))

    assert await _designer(stub).create_voice(prompt="x") == "voice_abc"
    assert len(stub.requests) == 2


@pytest.mark.parametrize(
    "reply", [error_response(503), raise_error(httpx.ReadTimeout)], ids=["503", "timeout"]
)
async def test_an_ambiguous_create_failure_is_not_retried(reply: object) -> None:
    """A server error or a timeout may have created a voice already: never create twice."""
    stub = GeminiHttpStub(reply, voice_response("voice_other"))  # type: ignore[arg-type]

    with pytest.raises(ProviderPermanentError):
        await _designer(stub).create_voice(prompt="x")
    assert len(stub.requests) == 1


async def test_a_voice_without_an_id_is_an_error() -> None:
    stub = GeminiHttpStub(httpx.Response(200, json={"type": "prompted"}))

    with pytest.raises(ProviderPermanentError, match="without an ID"):
        await _designer(stub).create_voice(prompt="x")


async def test_deletes_by_the_bare_voice_id() -> None:
    stub = GeminiHttpStub(empty_response())

    await _designer(stub).delete_voice("voice_abc")

    assert stub.requests == [("DELETE", "/v1beta/voices/voice_abc")]


async def test_a_voice_already_gone_counts_as_deleted() -> None:
    stub = GeminiHttpStub(error_response(404))

    await _designer(stub).delete_voice("voice_abc")


async def test_delete_retries_transient_errors_then_gives_up() -> None:
    retried = GeminiHttpStub(error_response(500), empty_response())
    await _designer(retried).delete_voice("voice_abc")
    assert len(retried.requests) == 2

    failing = GeminiHttpStub(error_response(500), error_response(500))
    with pytest.raises(ProviderTransientError):
        await _designer(failing, max_attempts=2).delete_voice("voice_abc")


async def test_without_an_api_key_voice_design_is_unavailable() -> None:
    designer = create_voice_designer(Settings(), SecretStr(""))

    assert isinstance(designer, UnavailableVoiceDesigner)
    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY"):
        await designer.create_voice(prompt="x")
