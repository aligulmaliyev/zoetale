"""An httpx transport stub for the RunPod Serverless API and a fake object storage (M25).

RunPod tests run the real `RunPodClient` against `RunPodHttpStub`, so request building,
retries, and error classification are exercised without network calls; `FakeObjectStorage`
keeps objects in memory and records what was uploaded with which Content-Type.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import SecretStr

from app.providers.runpod_client import RunPodClient

Reply = httpx.Response | Callable[[httpx.Request], httpx.Response]
TEST_RUNPOD_KEY = "rpa_TESTKEY0123456789abcdefghijklmnopqrstuvwxyz"


def run_accepted(job_id: str = "job-1") -> httpx.Response:
    return httpx.Response(200, json={"id": job_id, "status": "IN_QUEUE"})


def job_status(
    status: str,
    *,
    job_id: str = "job-1",
    delay_ms: int | None = None,
    execution_ms: int | None = None,
    output: Any = None,
    error: str | None = None,
) -> httpx.Response:
    body: dict[str, Any] = {"id": job_id, "status": status}
    if delay_ms is not None:
        body["delayTime"] = delay_ms
    if execution_ms is not None:
        body["executionTime"] = execution_ms
    if output is not None:
        body["output"] = output
    if error is not None:
        body["error"] = error
    return httpx.Response(200, json=body)


def http_status(status_code: int, text: str = "stub error") -> httpx.Response:
    return httpx.Response(status_code, text=text)


def raise_error(error_type: type[httpx.TransportError]) -> Reply:
    def reply(request: httpx.Request) -> httpx.Response:
        raise error_type("stub network error", request=request)

    return reply


@dataclass
class RunPodRequest:
    method: str
    path: str
    body: dict[str, Any] | None
    authorization: str | None


class RunPodHttpStub:
    """Replies with the queued responses in order and records every request."""

    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.requests: list[RunPodRequest] = []

    def add(self, *replies: Reply) -> None:
        self._replies.extend(replies)

    def client(self, *, max_attempts: int = 3) -> RunPodClient:
        transport = httpx.MockTransport(self._handle)
        return RunPodClient(
            SecretStr(TEST_RUNPOD_KEY),
            timeout_seconds=5,
            max_attempts=max_attempts,
            http_client=httpx.AsyncClient(transport=transport),
            retry_base_delay_seconds=0,
        )

    def paths(self, suffix: str) -> list[str]:
        """Requests whose path ends with `suffix` (e.g. "/run")."""
        return [r.path for r in self.requests if r.path.endswith(suffix)]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            RunPodRequest(
                request.method,
                request.url.path,
                body,
                request.headers.get("authorization"),
            )
        )
        if not self._replies:
            raise AssertionError("RunPodHttpStub received more requests than queued replies")
        reply = self._replies.pop(0)
        return reply if isinstance(reply, httpx.Response) else reply(request)


@dataclass
class FakeObjectStorage:
    objects: dict[str, bytes] = field(default_factory=dict)
    content_types: dict[str, str] = field(default_factory=dict)
    signed_puts: dict[str, str] = field(default_factory=dict)
    deleted: list[str] = field(default_factory=list)

    def presign_get(self, key: str) -> str:
        return f"https://storage.test/{key}?signed=get"

    def presign_put(self, key: str, content_type: str) -> str:
        self.signed_puts[key] = content_type
        return f"https://storage.test/{key}?signed=put"

    def worker_upload(self, key: str, data: bytes, content_type: str) -> None:
        """What a worker does with a presigned PUT URL: exactly the signed Content-Type."""
        if self.signed_puts.get(key) != content_type:
            raise AssertionError(f"{key} was signed for {self.signed_puts.get(key)!r}")
        self.objects[key] = data

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data
        self.content_types[key] = content_type

    async def get(self, key: str) -> bytes | None:
        return self.objects.get(key)

    async def exists(self, key: str) -> bool:
        return key in self.objects

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)
