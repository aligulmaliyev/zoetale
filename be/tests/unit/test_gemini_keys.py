"""The free Gemini key check (listing one model) against the HTTP stub."""

import httpx
import pytest
from google import genai
from pydantic import SecretStr

from app.errors import ProviderPermanentError, ProviderTransientError
from app.providers.gemini_keys import GeminiKeyValidator
from tests.fakes.gemini_http import GeminiHttpStub, error_response, raise_error

KEY = SecretStr("AIzaSyStubKey-0123456789abcdefghijklmn")


def _models() -> httpx.Response:
    return httpx.Response(200, json={"models": [{"name": "models/gemini-3.8-flash"}]})


def _validator(stub: GeminiHttpStub, keys: list[str] | None = None) -> GeminiKeyValidator:
    def client_for(api_key: SecretStr) -> genai.Client:
        if keys is not None:
            keys.append(api_key.get_secret_value())
        return stub.client()

    return GeminiKeyValidator(
        timeout_seconds=5, max_attempts=3, client_factory=client_for, retry_base_delay_seconds=0
    )


async def test_an_accepted_key_lists_one_model() -> None:
    stub = GeminiHttpStub(_models())
    keys: list[str] = []

    await _validator(stub, keys).validate(KEY)

    assert stub.requests == [("GET", "/v1beta/models")]
    assert keys == [KEY.get_secret_value()]


@pytest.mark.parametrize("status_code", [400, 401, 403])
async def test_a_rejected_key_is_a_permanent_error_with_its_status(status_code: int) -> None:
    stub = GeminiHttpStub(error_response(status_code, "API key not valid."))

    with pytest.raises(ProviderPermanentError) as raised:
        await _validator(stub).validate(KEY)

    assert raised.value.details["status_code"] == status_code
    assert len(stub.requests) == 1


async def test_a_server_error_is_retried() -> None:
    stub = GeminiHttpStub(error_response(503), _models())

    await _validator(stub).validate(KEY)

    assert len(stub.requests) == 2


async def test_an_unreachable_google_is_a_transient_error() -> None:
    stub = GeminiHttpStub(*(raise_error(httpx.ConnectError) for _ in range(3)))

    with pytest.raises(ProviderTransientError):
        await _validator(stub).validate(KEY)
