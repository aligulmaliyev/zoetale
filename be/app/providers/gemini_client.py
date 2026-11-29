"""Shared Gemini client setup and the single place that classifies Gemini SDK errors.

The Interactions API error classes (`RateLimitError`, `APITimeoutError`, ...) live in a
private SDK module, so errors are classified by duck typing: an integer `status_code`
attribute for HTTP errors, and httpx/asyncio timeout or transport errors in the cause chain
for network failures. google-genai is pinned in pyproject.toml because of this.
"""

import asyncio
import re
from dataclasses import dataclass
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import SecretStr

from app.db.enums import CostKind
from app.errors import (
    GEMINI_BILLING_MARKER,
    GeminiBillingError,
    ProviderError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.usage import Usage, report_usage

_TRANSIENT_STATUS_CODES = frozenset({408, 429})
# The SDK clamps `attempts` to at least one retry, so its built-in retry is disabled by
# limiting it to a status code the API never returns. `call_with_retry` owns retries.
_NEVER_RETRIED_STATUS_CODE = 599
_NETWORK_ERROR_CLASS_NAMES = frozenset({"APIConnectionError", "APITimeoutError"})
_MAX_ERROR_MESSAGE_CHARS = 500
# A 429 with a zero quota (e.g. "limit: 0 ... Free Tier") means the model is not offered on
# this API tier at all; waiting will not help.
_ZERO_QUOTA_PATTERN = re.compile(r"\blimit\W{0,3}0\b", re.IGNORECASE)


def create_gemini_client(
    api_key: SecretStr,
    *,
    httpx_async_client: httpx.AsyncClient | None = None,
) -> genai.Client:
    """Build a client with SDK-level retries disabled. `httpx_async_client` is for tests."""
    if not api_key.get_secret_value():
        raise ProviderPermanentError("GEMINI_API_KEY is not set.", {"provider": "gemini"})
    http_options = types.HttpOptions(
        retry_options=types.HttpRetryOptions(
            attempts=1, http_status_codes=[_NEVER_RETRIED_STATUS_CODE]
        ),
        httpx_async_client=httpx_async_client,
    )
    return genai.Client(api_key=api_key.get_secret_value(), http_options=http_options)


@dataclass(frozen=True)
class InteractionOutput:
    text: str
    image_base64: str | None
    image_mime_type: str | None
    audio_base64: str | None
    audio_mime_type: str | None
    status: str


async def create_interaction(
    client: genai.Client, *, timeout_seconds: float, usage_kind: CostKind, **request: Any
) -> InteractionOutput:
    """The only place that calls `interactions.create`.

    Always sends `store=False`: we keep no server-side history and do not leave user
    prompts on Google's side. Enforces a hard timeout and maps SDK errors. Reports the
    call's token usage (as `usage_kind`) for the cost ledger.
    """
    try:
        async with asyncio.timeout(timeout_seconds):
            response = await client.aio.interactions.create(
                **request, store=False, timeout=timeout_seconds
            )
    except Exception as error:
        raise to_provider_error(error) from error
    # The public `interactions.Interaction` alias does not match the runtime class for
    # type checkers, so the non-streaming response is read by attribute.
    if not hasattr(response, "status"):
        raise ProviderPermanentError(
            "Gemini returned a stream; expected one response.", {"provider": "gemini"}
        )
    report_usage(interaction_usage(response, kind=usage_kind, model=str(request.get("model"))))
    output_image = getattr(response, "output_image", None)
    output_audio = getattr(response, "output_audio", None)
    return InteractionOutput(
        text=getattr(response, "output_text", None) or "",
        image_base64=getattr(output_image, "data", None),
        image_mime_type=getattr(output_image, "mime_type", None),
        audio_base64=getattr(output_audio, "data", None),
        audio_mime_type=getattr(output_audio, "mime_type", None),
        status=str(getattr(response, "status", "")),
    )


def interaction_usage(response: Any, *, kind: CostKind, model: str) -> Usage:
    """Token counts of an interaction: input, output, thinking, and image / audio output."""
    usage = getattr(response, "usage", None)
    units: dict[str, int] = {}
    for name, field_name in (
        ("input_tokens", "total_input_tokens"),
        ("output_tokens", "total_output_tokens"),
        ("thought_tokens", "total_thought_tokens"),
        # M32: input tokens served from Gemini's implicit cache (counted at the full input
        # price in the ledger: an upper bound).
        ("cached_tokens", "total_cached_tokens"),
    ):
        value = getattr(usage, field_name, None)
        if isinstance(value, int):
            units[name] = value
    for item in getattr(usage, "output_tokens_by_modality", None) or []:
        modality, tokens = getattr(item, "modality", None), getattr(item, "tokens", None)
        if modality in ("image", "audio") and isinstance(tokens, int):
            units[f"output_{modality}_tokens"] = tokens
    # M33: audio input (the speech check), priced as `input_audio` when the table has it.
    for item in getattr(usage, "input_tokens_by_modality", None) or []:
        modality, tokens = getattr(item, "modality", None), getattr(item, "tokens", None)
        if modality == "audio" and isinstance(tokens, int):
            units["input_audio_tokens"] = tokens
    return Usage(kind=kind, provider="gemini", model=model, units=units)


# M37: a Gemini timeout or connection error that still fails after the retries starts with
# this text (the Script page and the Home banner recognise it).
NETWORK_PROBLEM_MARKER = "Network problem: could not reach Gemini"


def to_provider_error(error: BaseException) -> ProviderError:
    """Map any exception raised by a Gemini SDK call to our provider error types.

    Interactions and voices errors carry `status_code`; the models API (the key check's
    `models.list`) raises `genai.errors.APIError` with `code`.
    """
    status_code = getattr(error, "status_code", None)
    if status_code is None and isinstance(error, genai_errors.APIError):
        status_code = error.code
    message = _short_message(error)
    if isinstance(status_code, int):
        details: dict[str, object] = {"provider": "gemini", "status_code": status_code}
        if status_code == 429 and _ZERO_QUOTA_PATTERN.search(str(error)):
            return ProviderPermanentError(
                "Model not available on this API tier; enable billing.",
                {**details, "reason": "quota_limit_zero"},
            )
        if status_code == 402:
            # M34: "prepayment credits are depleted": nothing was made or charged.
            return GeminiBillingError(
                f"{GEMINI_BILLING_MARKER}: {message}", {**details, "reason": "gemini_billing"}
            )
        if status_code in _TRANSIENT_STATUS_CODES or status_code >= 500:
            return ProviderTransientError(f"Gemini HTTP {status_code}: {message}", details)
        return ProviderPermanentError(f"Gemini HTTP {status_code}: {message}", details)
    if _is_network_error(error):
        # M37: the text the interface shows as a network problem.
        return ProviderTransientError(
            f"{NETWORK_PROBLEM_MARKER} ({message})", {"provider": "gemini", "is_network": True}
        )
    return ProviderPermanentError(f"Gemini call failed: {message}", {"provider": "gemini"})


def _is_network_error(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TimeoutError | httpx.TransportError):
            return True
        if any(cls.__name__ in _NETWORK_ERROR_CLASS_NAMES for cls in type(current).__mro__):
            return True
        current = current.__cause__ or current.__context__
    return False


def _short_message(error: BaseException) -> str:
    text = str(error) or type(error).__name__
    return text[:_MAX_ERROR_MESSAGE_CHARS]
