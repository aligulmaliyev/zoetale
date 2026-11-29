"""The only HTTP client for RunPod Serverless (M25): `/run`, `/status/{id}`, `/cancel/{id}`.

Checked against the RunPod docs ("Send API requests", "Operation reference", "Execution
policies", "Pricing") on 2026-11-16:
- Base URL `https://api.runpod.ai/v2/{endpoint_id}`; header `Authorization: Bearer <key>`.
- `POST /run` queues a job and answers `{"id", "status": "IN_QUEUE"}`; the request body is
  at most 10 MB (`/runsync` 20 MB), which is why inputs and outputs travel through object
  storage as presigned URLs.
- `GET /status/{id}` answers `{"id", "status", "delayTime", "executionTime", "output"}`
  (`error` when it failed); statuses `IN_QUEUE`, `IN_PROGRESS`, `COMPLETED`, `FAILED`,
  `CANCELLED`, `TIMED_OUT`. `delayTime` (queue + cold start) and `executionTime` are in
  milliseconds (the docs' examples and benchmarking guide; the reference does not name the
  unit).
- A `/run` result is kept for 30 minutes after the job completes (`/runsync`: 1 minute);
  afterwards the job is unknown. We assume `404` then (not documented).
- `POST /cancel/{id}` stops a queued or running job.
- `policy` on `/run`: `executionTimeout` (ms, 5 s to 7 days, default 10 min) and `ttl`
  (ms, the job's whole life in the queue and running, 10 s to 7 days, default 24 h).
- Billing is per second of a worker's life, from its start until it stops: cold start,
  execution, and the idle timeout after the last job.

`/run` is paid work: it is retried only on 429. A timeout or a 5xx may already have queued a
job, which a retry would run (and bill) twice. Status and cancel are free and retried on
every transient error. The API key is sent only in the header, never logged.
"""

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from app.errors import ProviderError, ProviderPermanentError, ProviderTransientError
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry
from app.security.redaction import redact, register_secret

logger = logging.getLogger(__name__)

RUNPOD_API_BASE_URL = "https://api.runpod.ai/v2"
_RATE_LIMITED_STATUS_CODE = 429
_TRANSIENT_STATUS_CODES = frozenset({408, 429})
_MAX_ERROR_MESSAGE_CHARS = 500
PENDING_STATUSES = frozenset({"IN_QUEUE", "IN_PROGRESS"})
FINISHED_STATUSES = frozenset({"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"})


@dataclass(frozen=True)
class RunPodPolicy:
    """`policy` of a `/run`: how long the job may run, and live in all (seconds)."""

    execution_timeout_seconds: int
    ttl_seconds: int

    def body(self) -> dict[str, int]:
        return {
            "executionTimeout": self.execution_timeout_seconds * 1000,
            "ttl": self.ttl_seconds * 1000,
        }


def run_body(job_input: dict[str, Any], policy: RunPodPolicy) -> dict[str, Any]:
    """The JSON body of `/run` (pure): what `run` sends and `scripts/try_video.py` prints."""
    return {"input": job_input, "policy": policy.body()}


@dataclass(frozen=True)
class RunPodJobStatus:
    job_id: str
    status: str
    delay_ms: int
    execution_ms: int
    output: Any
    error: str | None

    @property
    def is_pending(self) -> bool:
        return self.status in PENDING_STATUSES


class RunPodClient:
    def __init__(
        self,
        api_key: SecretStr,
        *,
        timeout_seconds: float,
        max_attempts: int,
        base_url: str = RUNPOD_API_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        if not api_key.get_secret_value():
            raise ProviderPermanentError("RUNPOD_API_KEY is not set.", {"provider": "runpod"})
        # Masked in every log line and error, even one that quotes it back.
        register_secret(api_key.get_secret_value())
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._base_url = base_url.rstrip("/")
        self._http = http_client or httpx.AsyncClient()
        self._retry_base_delay_seconds = retry_base_delay_seconds

    async def run(self, endpoint_id: str, job_input: dict[str, Any], policy: RunPodPolicy) -> str:
        """Queue one paid job; its id. Retried only when rate limited (429)."""

        async def attempt() -> str:
            body = await self._request(
                "POST",
                f"/{endpoint_id}/run",
                json=run_body(job_input, policy),
            )
            job_id = body.get("id") if isinstance(body, dict) else None
            if not isinstance(job_id, str) or not job_id:
                raise ProviderPermanentError(
                    "RunPod answered /run without a job id.", {"provider": "runpod"}
                )
            return job_id

        return await call_with_retry(
            attempt,
            operation_name="RunPod /run",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
            is_retryable=lambda error: (
                error.details.get("status_code") == _RATE_LIMITED_STATUS_CODE
            ),
        )

    async def status(self, endpoint_id: str, job_id: str) -> RunPodJobStatus | None:
        """The job's status, or None when RunPod no longer knows it (404: its result
        expired, 30 minutes after it completed)."""

        async def attempt() -> RunPodJobStatus | None:
            body = await self._request("GET", f"/{endpoint_id}/status/{job_id}", missing_ok=True)
            return None if body is None else parse_status(body, job_id)

        return await call_with_retry(
            attempt,
            operation_name="RunPod /status",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def cancel(self, endpoint_id: str, job_id: str) -> None:
        async def attempt() -> None:
            await self._request("POST", f"/{endpoint_id}/cancel/{job_id}", missing_ok=True)

        await call_with_retry(
            attempt,
            operation_name="RunPod /cancel",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        missing_ok: bool = False,
    ) -> Any:
        try:
            response = await self._http.request(
                method,
                f"{self._base_url}{path}",
                json=json,
                headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
                timeout=self._timeout_seconds,
            )
        except httpx.HTTPError as error:
            raise to_runpod_error(error) from None
        if missing_ok and response.status_code == httpx.codes.NOT_FOUND:
            return None
        if not response.is_success:
            raise http_error(response.status_code, response.text)
        try:
            return response.json()
        except ValueError:
            raise ProviderTransientError(
                "RunPod answered with something that is not JSON.", {"provider": "runpod"}
            ) from None


def parse_status(body: Any, job_id: str) -> RunPodJobStatus:
    """A `/status` answer (pure). An unexpected shape is transient: asked again later."""
    status = body.get("status") if isinstance(body, dict) else None
    if not isinstance(status, str) or status not in PENDING_STATUSES | FINISHED_STATUSES:
        raise ProviderTransientError(
            f"RunPod answered /status with an unexpected status: {status!r}.",
            {"provider": "runpod"},
        )
    error = body.get("error")
    return RunPodJobStatus(
        job_id=str(body.get("id") or job_id),
        status=status,
        delay_ms=_milliseconds(body.get("delayTime")),
        execution_ms=_milliseconds(body.get("executionTime")),
        output=body.get("output"),
        error=redact(str(error))[:_MAX_ERROR_MESSAGE_CHARS] if error else None,
    )


def _milliseconds(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        return 0
    return round(value)


def http_error(status_code: int, text: str) -> ProviderError:
    """Classified like Gemini's: 408, 429, and 5xx are transient; other 4xx permanent."""
    message = f"RunPod HTTP {status_code}: {redact(text)[:_MAX_ERROR_MESSAGE_CHARS]}"
    details: dict[str, object] = {"provider": "runpod", "status_code": status_code}
    if status_code in _TRANSIENT_STATUS_CODES or status_code >= 500:
        return ProviderTransientError(message, details)
    return ProviderPermanentError(message, details)


def to_runpod_error(error: httpx.HTTPError) -> ProviderError:
    """A network error or timeout: transient, without a status (it may have reached
    RunPod)."""
    return ProviderTransientError(
        f"RunPod network error: {type(error).__name__}", {"provider": "runpod"}
    )
