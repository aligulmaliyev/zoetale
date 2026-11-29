"""Resend as the email sender (M50, `plans/milestones/M50/M50-decisions.md` D4).

Plain HTTP with `httpx`, like our other providers (no SDK): `POST /emails` with the
platform's `RESEND_API_KEY` as a bearer token, a `User-Agent` (Resend refuses requests
without one), and the message's id as `Idempotency-Key`: Resend keeps a key for 24 hours and
answers a repeated request with the first answer, without sending again. Every attempt of
one email therefore goes out once, whatever is retried.

Errors (Resend's docs, checked 2026-11-24): 429 `rate_limit_exceeded` and 409
`concurrent_idempotent_requests`, 5xx, timeouts, and connection errors are transient;
429 `daily_quota_exceeded` / `monthly_quota_exceeded` and every other 4xx are permanent;
409 `invalid_idempotent_request` means an earlier attempt used the key (`EmailAlreadySent`).
The key never leaves the `Authorization` header; error messages are redacted.
"""

import logging
from typing import Any

import httpx
from pydantic import SecretStr

from app.errors import EmailAlreadySent, ProviderPermanentError, ProviderTransientError
from app.providers.base import OutgoingEmail
from app.security.redaction import redact, register_secret

logger = logging.getLogger(__name__)

RESEND_API_BASE_URL = "https://api.resend.com"
# A generic client name (no personal details).
USER_AGENT = "zoetale-app/1.0"
_QUOTA_ERRORS = frozenset({"daily_quota_exceeded", "monthly_quota_exceeded"})
_RETRYABLE_CONFLICTS = frozenset({"concurrent_idempotent_requests"})
_ALREADY_USED = "invalid_idempotent_request"
_MESSAGE_MAX_CHARS = 300


def resend_body(email: OutgoingEmail) -> dict[str, Any]:
    """The JSON body of `POST /emails` (pure)."""
    body: dict[str, Any] = {
        "from": email.sender,
        "to": [email.to],
        "subject": email.subject,
        "html": email.html,
        "text": email.text,
        "reply_to": email.reply_to,
    }
    if email.headers:
        body["headers"] = dict(email.headers)
    if email.tags:
        body["tags"] = [{"name": name, "value": value} for name, value in email.tags]
    return body


def _error_parts(response: httpx.Response) -> tuple[str, str]:
    """Resend's error name and message (its body is JSON with `name` and `message`; the
    shape is not documented, so anything else is read as text)."""
    try:
        data = response.json()
    except ValueError:
        return "", response.text[:_MESSAGE_MAX_CHARS]
    if not isinstance(data, dict):
        return "", str(data)[:_MESSAGE_MAX_CHARS]
    return str(data.get("name") or ""), str(data.get("message") or "")[:_MESSAGE_MAX_CHARS]


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def classify_response(response: httpx.Response) -> Exception | None:
    """The error an answer means, or None for success (pure)."""
    if response.is_success:
        return None
    name, message = _error_parts(response)
    text = redact(f"Resend answered {response.status_code} {name}: {message}".strip())
    details: dict[str, Any] = {"status": response.status_code, "name": name}
    if response.status_code == 409 and name == _ALREADY_USED:
        return EmailAlreadySent(text, details)
    if response.status_code == 429 and name in _QUOTA_ERRORS:
        return ProviderPermanentError(text, details)
    if response.status_code == 429 or (
        response.status_code == 409 and name in _RETRYABLE_CONFLICTS
    ):
        retry_after = _retry_after_seconds(response)
        if retry_after is not None:
            details["retry_after_seconds"] = retry_after
        return ProviderTransientError(text, details)
    if response.status_code >= 500:
        return ProviderTransientError(text, details)
    return ProviderPermanentError(text, details)


class ResendEmailSender:
    name = "resend"

    def __init__(
        self,
        *,
        api_key: SecretStr,
        timeout_seconds: float,
        base_url: str = RESEND_API_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key.get_secret_value():
            raise ValueError("RESEND_API_KEY is needed to send with Resend.")
        register_secret(api_key.get_secret_value())
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._base_url = base_url.rstrip("/")
        self._http_client = http_client

    async def send(self, email: OutgoingEmail) -> str:
        headers = {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "User-Agent": USER_AGENT,
            "Idempotency-Key": email.idempotency_key,
        }
        url = f"{self._base_url}/emails"
        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    url, json=resend_body(email), headers=headers, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=resend_body(email), headers=headers)
        except httpx.TimeoutException as error:
            raise ProviderTransientError(
                f"Resend did not answer in time ({type(error).__name__})."
            ) from None
        except httpx.TransportError as error:
            raise ProviderTransientError(
                f"Could not reach Resend ({type(error).__name__})."
            ) from None
        problem = classify_response(response)
        if problem is not None:
            raise problem
        try:
            message_id = response.json().get("id")
        except (ValueError, AttributeError):
            message_id = None
        if not isinstance(message_id, str) or not message_id:
            raise ProviderPermanentError("Resend accepted the email but gave no id.")
        return message_id
