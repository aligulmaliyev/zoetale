import logging
import math
import socket
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from starlette.exceptions import HTTPException

from app import error_log
from app.logging_config import REQUEST_ID_HEADER, log_context
from app.security.redaction import redact, redact_value

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base for all domain errors; mapped to the API error envelope in one place."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        # An error may quote a provider's answer: API keys never survive into its message,
        # its details, the job's `error_message`, a log line, or a response.
        message = redact(message)
        super().__init__(message)
        self.message = message
        self.details = redact_value(details or {})
        # M41: sent as `Retry-After` (429, 503).
        self.retry_after_seconds = retry_after_seconds


def seconds_until(moment: datetime, now: datetime) -> int:
    """Whole seconds from `now` to `moment`, at least 1 (a `Retry-After` value)."""
    return max(1, math.ceil((moment - now).total_seconds()))


class NotSignedInError(AppError):
    """No valid session: the browser signs in again."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "not_signed_in"


class ForbiddenError(AppError):
    """Signed in (or trying to), but not allowed: an email outside the allowlist, a disabled
    user, a missing 18+ confirmation, or a failed CSRF check."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"


class EngineNotAllowedError(ForbiddenError):
    """A platform engine (M25: the RunPod video engines, paid by the platform) the user's
    role may not use."""

    code = "engine_not_allowed"


class ConfigurationError(Exception):
    """The server's settings are unsafe or incomplete; it refuses to start."""


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class InvalidInputError(AppError):
    """The request is well-formed but a value is out of range for the current data."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_input"


class PayloadTooLargeError(AppError):
    """An upload is larger than allowed."""

    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "payload_too_large"


class ServiceUnavailableError(AppError):
    """M41: the database cannot be reached, or the server is shutting down: try again soon."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "unavailable"


class StorageFullError(ServiceUnavailableError):
    """M49: the disk under the media storage is critically full: work that writes files,
    and uploads, wait until there is room again (reading still works)."""

    code = "storage_full"


class BillingUnavailableError(AppError):
    """M48: payments are switched off (`BILLING_PROVIDER=off`) until Paddle is ready. Not
    a short outage, so no `Retry-After`."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "billing_unavailable"


class BillingProviderError(AppError):
    """M52: the payment provider refused a request or could not be reached. The message is
    the provider's own sentence (never a key); nothing changed there."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "billing_provider_error"


class MaintenanceError(ServiceUnavailableError):
    """M43: the studio is read-only for maintenance."""

    code = "maintenance"


class FeatureDisabledError(ForbiddenError):
    """M43: an admin switched this feature off (for everyone, the plan, or the user)."""

    code = "feature_disabled"


class RateLimitedError(AppError):
    """M38: too many requests from one client (the public waitlist form)."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"


class InvalidCredentialsError(AppError):
    """M40: an admin sign-in refused. One answer for every reason (unknown email, not an
    admin, disabled, no password, locked, wrong password), so it reveals nothing."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_credentials"


class InvalidSignatureError(AppError):
    """M50: a webhook whose signature does not verify (or is too old)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_signature"


class InvalidCodeError(AppError):
    """M40: a wrong or already used authenticator code."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_code"


class ChallengeExpiredError(AppError):
    """M40: the code step's challenge is expired, forged, or already used: sign in again."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "challenge_expired"


class TotpRequiredError(ForbiddenError):
    """M40: the panel needs an authenticator code turned on first (ADMIN_REQUIRE_TOTP);
    only the Security page works until then."""

    code = "totp_required"


class WrongPasswordError(InvalidInputError):
    """M40: the current password given on the Security page is not the admin's."""

    code = "wrong_password"


class InvalidTransitionError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "invalid_transition"


class StorageQuotaExceededError(InvalidTransitionError):
    """M38 (M23): the user's files already fill their storage quota (`details`:
    `used_bytes`, `limit_bytes`); deleting old work frees space."""

    code = "storage_quota_exceeded"


class BudgetExceededError(InvalidTransitionError):
    """Paid work would take a series past its spending limit (`details`: remaining_usd,
    estimate_usd)."""

    code = "budget_exceeded"


class InsufficientCreditsError(BudgetExceededError):
    """M42: the user's credits do not cover the work (`details`: needed, available). A
    budget error, so automatic work is skipped exactly as past a series budget."""

    code = "insufficient_credits"


class GoneError(AppError):
    """M42: a route that no longer does anything (users' own Gemini keys)."""

    status_code = status.HTTP_410_GONE
    code = "gone"


class TermsNotAcknowledgedError(InvalidTransitionError):
    """Saving a key needs the current version of the Gemini terms acknowledged (M22)."""

    code = "terms_not_acknowledged"


class EncryptionNotConfiguredError(InvalidTransitionError):
    """M40: storing a secret (an authenticator key) needs ENCRYPTION_MASTER_KEYS."""

    code = "encryption_not_configured"


class EngineNotConfiguredError(InvalidTransitionError):
    """M42: work for a real engine this server cannot pay for (no platform key). Replaced
    M22's `api_key_required`: the platform pays for every engine."""

    code = "engine_not_configured"


class EngineDisabledError(InvalidTransitionError):
    """M43: an admin turned the engine off (an outage); queued work waits for it."""

    code = "engine_disabled"


class CouponInvalidError(InvalidInputError):
    """M43: the coupon is unknown, inactive, expired, used up, or not for this item."""

    code = "coupon_invalid"


class GiftInvalidError(InvalidInputError):
    """M47: no gift has this code."""

    code = "gift_invalid"


class GiftUnavailableError(InvalidTransitionError):
    """M47: the gift cannot be claimed now (`details.reason`: `gift_paused`,
    `gift_expired`, `gift_all_taken`, `gift_already_claimed`, `gift_not_for_admins`)."""

    code = "gift_unavailable"


class CostChangedError(InvalidTransitionError):
    """The cost the user saw (`expected_cost_usd`) is not what the work costs now."""

    code = "cost_changed"


class JobRunningError(InvalidTransitionError):
    """M36: a job a handler is executing right now cannot be cancelled."""

    code = "job_running"


class InputsChangedError(InvalidTransitionError):
    """M36: "Use this version again" for a version made from inputs that changed since
    (`details.changed`)."""

    code = "inputs_changed"


class LipSyncNotPossibleError(InvalidTransitionError):
    """A scene whose clip cannot be lip-synced (M25); `details["reason"]` says why."""

    code = "lip_sync_not_possible"


class JobWait(Exception):  # noqa: N818 - a signal to the runner, not an error
    """Raised by a handler that waits on a long-running operation: the runner puts the job
    back in the queue for `delay_seconds` without counting an attempt."""

    def __init__(self, delay_seconds: float, reason: str) -> None:
        super().__init__(reason)
        self.delay_seconds = delay_seconds
        self.reason = reason


class JobFailed(AppError):  # noqa: N818 - named for what the runner does with it
    """A job cannot succeed however often it runs (e.g. a clip's segments have no sound):
    like a `ProviderError`, the runner fails it at once and never retries it."""

    status_code = status.HTTP_409_CONFLICT
    code = "job_failed"


class FfmpegError(AppError):
    """ffmpeg could not be started, timed out, or exited with a non-zero code."""

    code = "ffmpeg_failed"


class StorageError(AppError):
    """A media file could not be read or written, or a path left STORAGE_ROOT."""

    code = "storage_error"


class ProviderError(AppError):
    """An external AI/TTS service failed; raised only by code in `app/providers/`."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "provider_error"


class ProviderTransientError(ProviderError):
    """Timeouts, rate limits, 5xx, connection drops: safe to retry with backoff."""

    code = "provider_unavailable"


class ProviderPermanentError(ProviderError):
    """Bad request, auth, safety block, empty result: retrying will not help."""

    code = "provider_rejected"


class EmailAlreadySent(ProviderPermanentError):  # noqa: N818 - what happened, not a failure
    """M50: the provider refused the idempotency key because an earlier attempt of the same
    email already used it (with a body that differs a little, e.g. a balance read again):
    that attempt reached it, so the email counts as sent."""

    code = "email_already_sent"


class GeminiBillingError(ProviderPermanentError):
    """M34: Gemini answered HTTP 402: the key's prepaid balance is used up. Never retried;
    its message starts with `GEMINI_BILLING_MARKER`, which the interface recognises."""

    code = "gemini_billing"


GEMINI_BILLING_MARKER = "Gemini billing (HTTP 402, gemini_billing)"


class ProviderValidationError(ProviderPermanentError):
    """The provider answered, but the output does not match the expected schema."""

    code = "provider_invalid_output"


def _request_id(request: Request) -> str | None:
    """The request's id (M41, `app/api/request_id.py`), when the middleware gave it one."""
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


def _error_body(
    request: Request, code: str, message: str, details: dict[str, Any]
) -> dict[str, Any]:
    details = redact_value(details)
    request_id = _request_id(request)
    if request_id is not None:
        details = {**details, "request_id": request_id}
    return {"error": {"code": code, "message": redact(message), "details": details}}


def _record(request: Request, status_code: int, code: str) -> None:
    error_log.record(
        status=status_code,
        code=code,
        method=request.method,
        path=request.url.path,
        request_id=_request_id(request),
    )


def _headers(request: Request, retry_after_seconds: int | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    request_id = _request_id(request)
    if request_id is not None:
        headers[REQUEST_ID_HEADER] = request_id
    if retry_after_seconds is not None:
        headers["Retry-After"] = str(retry_after_seconds)
    return headers


def _without_inputs(errors: Sequence[Any]) -> list[Any]:
    """Validation errors without the submitted values (`input`): a rejected body may hold
    a secret (an API key), and the field and reason are enough to fix it."""
    return [
        {key: value for key, value in error.items() if key != "input"}
        if isinstance(error, dict)
        else error
        for error in errors
    ]


async def _handle_app_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, AppError):
        raise error
    _record(request, error.status_code, error.code)
    return JSONResponse(
        status_code=error.status_code,
        content=_error_body(request, error.code, error.message, error.details),
        headers=_headers(request, error.retry_after_seconds),
    )


async def _handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, RequestValidationError):
        raise error
    errors = error.errors()
    _record(request, status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=_error_body(
            request,
            "validation_error",
            _validation_message(errors),
            {"errors": jsonable_encoder(_without_inputs(errors))},
        ),
        headers=_headers(request),
    )


def _validation_message(errors: Sequence[Any]) -> str:
    """A body-level rule's own message (a model validator on the whole body), otherwise a
    generic one; field errors are listed in `details`."""
    if len(errors) == 1:
        (only,) = errors
        context = only.get("ctx") or {}
        if only.get("type") == "value_error" and tuple(only.get("loc", ())) == ("body",):
            return str(context.get("error") or "The request is invalid.")
    return "The request is invalid."


async def _handle_http_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, HTTPException):
        raise error
    code = "not_found" if error.status_code == status.HTTP_404_NOT_FOUND else "http_error"
    _record(request, error.status_code, code)
    return JSONResponse(
        status_code=error.status_code,
        content=_error_body(request, code, str(error.detail), {}),
        headers={**_headers(request), **(error.headers or {})},
    )


def is_database_unreachable(error: BaseException) -> bool:
    """A connection to the database could not be made or was lost (not a bad query)."""
    if isinstance(error, (OperationalError, InterfaceError)):
        cause = error.orig if isinstance(error, DBAPIError) else None
        return isinstance(cause, (OSError, ConnectionError)) or (
            "connect" in str(error).lower() or "closed" in str(error).lower()
        )
    return isinstance(error, (ConnectionRefusedError, socket.gaierror))


DATABASE_RETRY_AFTER_SECONDS = 5


async def _handle_database_error(request: Request, error: Exception) -> JSONResponse:
    if not is_database_unreachable(error):
        return await _handle_unexpected_error(request, error)
    with log_context(request_id=_request_id(request)):
        logger.error("Database unreachable", exc_info=error)
    unavailable = ServiceUnavailableError(
        "Zoetale is busy or restarting. Try again in a moment.",
        retry_after_seconds=DATABASE_RETRY_AFTER_SECONDS,
    )
    return await _handle_app_error(request, unavailable)


async def _handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    if is_database_unreachable(error):
        return await _handle_database_error(request, error)
    # Logged once, with the request id in the log context; the response never carries the
    # exception's text.
    with log_context(request_id=_request_id(request)):
        logger.exception("Unhandled error", exc_info=error)
    _record(request, status.HTTP_500_INTERNAL_SERVER_ERROR, "internal_error")
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=_error_body(request, "internal_error", "Something went wrong on our side.", {}),
        headers=_headers(request),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Every error response uses the envelope from CLAUDE.md §7 and carries the request id."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.add_exception_handler(OperationalError, _handle_database_error)
    app.add_exception_handler(InterfaceError, _handle_database_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)
