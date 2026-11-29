"""Error classification and client setup, run against the real SDK with a stubbed transport.

These tests guard the SDK internals the classifier relies on; run them before bumping the
pinned google-genai version.
"""

import httpx
import pytest
from pydantic import SecretStr

from app.db.enums import CostKind
from app.errors import (
    GEMINI_BILLING_MARKER,
    GeminiBillingError,
    ProviderError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.gemini_client import (
    create_gemini_client,
    create_interaction,
    interaction_usage,
    to_provider_error,
)
from app.providers.usage import collect_usage
from tests.fakes.gemini_http import (
    GeminiHttpStub,
    Reply,
    error_response,
    raise_error,
    text_interaction,
)


async def _sdk_error(reply: Reply) -> Exception:
    """Run one SDK call against the stub and return the raw exception it raises."""
    stub = GeminiHttpStub(reply)
    try:
        await stub.client().aio.interactions.create(model="stub-model", input="hi")
    except Exception as error:
        return error
    raise AssertionError("expected the SDK call to fail")


@pytest.mark.parametrize("status_code", [408, 429, 500, 502, 503, 504])
async def test_retryable_http_statuses_are_transient(status_code: int) -> None:
    error = to_provider_error(await _sdk_error(error_response(status_code)))

    assert isinstance(error, ProviderTransientError)
    assert error.details["status_code"] == status_code


async def test_zero_quota_429_is_permanent_with_billing_hint() -> None:
    message = (
        "You exceeded your current quota. Quota exceeded for metric: "
        "generativelanguage.googleapis.com/generate_content_free_tier_requests, "
        "limit: 0, model: gemini-3.1-flash-image. Free Tier."
    )

    error = to_provider_error(await _sdk_error(error_response(429, message)))

    assert isinstance(error, ProviderPermanentError)
    assert error.message == "Model not available on this API tier; enable billing."
    assert error.details["reason"] == "quota_limit_zero"


async def test_zero_quota_429_is_not_retried() -> None:
    stub = GeminiHttpStub(error_response(429, "Quota exceeded, limit: 0"))

    with pytest.raises(ProviderPermanentError):
        await create_interaction(
            stub.client(), timeout_seconds=5, usage_kind=CostKind.text, model="m", input="hi"
        )

    assert len(stub.request_bodies) == 1


async def test_402_is_a_billing_error_never_retried() -> None:
    """M34: an empty prepaid balance is permanent, with a stable code and marker."""
    stub = GeminiHttpStub(
        error_response(402, "Your prepayment credits are depleted. Please top up.")
    )

    with pytest.raises(GeminiBillingError) as raised:
        await create_interaction(
            stub.client(), timeout_seconds=5, usage_kind=CostKind.text, model="m", input="hi"
        )

    error = raised.value
    assert (error.code, error.details["reason"]) == ("gemini_billing", "gemini_billing")
    assert error.message.startswith(f"{GEMINI_BILLING_MARKER}: ")
    assert "prepayment credits are depleted" in error.message
    assert len(stub.request_bodies) == 1


async def test_ordinary_rate_limit_stays_transient() -> None:
    message = "Quota exceeded for metric: requests per minute, limit: 10"

    error = to_provider_error(await _sdk_error(error_response(429, message)))

    assert isinstance(error, ProviderTransientError)


@pytest.mark.parametrize("status_code", [400, 401, 403, 404])
async def test_client_http_statuses_are_permanent(status_code: int) -> None:
    error = to_provider_error(await _sdk_error(error_response(status_code)))

    assert isinstance(error, ProviderPermanentError)
    assert error.details["status_code"] == status_code


@pytest.mark.parametrize("network_error", [httpx.ReadTimeout, httpx.ConnectError])
async def test_network_failures_are_transient(network_error: type[httpx.TransportError]) -> None:
    error = to_provider_error(await _sdk_error(raise_error(network_error)))

    assert isinstance(error, ProviderTransientError)


def test_asyncio_timeout_is_transient() -> None:
    assert isinstance(to_provider_error(TimeoutError()), ProviderTransientError)


def test_unknown_errors_are_permanent() -> None:
    assert isinstance(to_provider_error(RuntimeError("surprise")), ProviderPermanentError)


async def test_sdk_does_not_retry_on_its_own() -> None:
    stub = GeminiHttpStub(error_response(429), error_response(429))

    with pytest.raises(ProviderTransientError):
        await create_interaction(
            stub.client(), timeout_seconds=5, usage_kind=CostKind.text, model="m", input="hi"
        )

    assert len(stub.request_bodies) == 1


async def test_every_interaction_is_sent_with_store_false() -> None:
    stub = GeminiHttpStub(text_interaction("hello"))

    output = await create_interaction(
        stub.client(), timeout_seconds=5, usage_kind=CostKind.text, model="m", input="hi"
    )

    assert output.text == "hello"
    assert stub.request_bodies[0]["store"] is False


def test_missing_api_key_is_rejected() -> None:
    with pytest.raises(ProviderError, match="GEMINI_API_KEY"):
        create_gemini_client(SecretStr(""))


async def test_every_interaction_reports_its_token_usage() -> None:
    body = {
        "id": "stub",
        "status": "completed",
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": "hi"}]}],
        "usage": {
            "total_input_tokens": 120,
            "total_output_tokens": 1200,
            "total_thought_tokens": 300,
            "output_tokens_by_modality": [
                {"modality": "image", "tokens": 1120},
                {"modality": "text", "tokens": 80},
            ],
        },
    }
    stub = GeminiHttpStub(httpx.Response(200, json=body))

    with collect_usage() as usages:
        await create_interaction(
            stub.client(), timeout_seconds=5, usage_kind=CostKind.image, model="img", input="x"
        )

    (usage,) = usages
    assert (usage.kind, usage.provider, usage.model) == (CostKind.image, "gemini", "img")
    assert usage.units == {
        "input_tokens": 120,
        "output_tokens": 1200,
        "thought_tokens": 300,
        "output_image_tokens": 1120,
    }


def test_a_response_without_usage_reports_no_units() -> None:
    assert interaction_usage(object(), kind=CostKind.text, model="m").units == {}


def test_models_api_errors_are_classified_by_their_code() -> None:
    from google.genai import errors

    rate_limited = errors.ClientError(429, {"error": {"message": "slow down"}})
    bad_request = errors.ClientError(400, {"error": {"message": "bad duration"}})
    server = errors.ServerError(503, {"error": {"message": "busy"}})

    assert isinstance(to_provider_error(rate_limited), ProviderTransientError)
    assert to_provider_error(rate_limited).details["status_code"] == 429
    assert isinstance(to_provider_error(bad_request), ProviderPermanentError)
    assert isinstance(to_provider_error(server), ProviderTransientError)
