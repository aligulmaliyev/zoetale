"""A Paddle Billing API stand-in for tests (no network): records every request and answers
what Paddle answers (shapes from Paddle's API reference, checked 2026-11-21)."""

import json
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class PaddleStub:
    """Answers `status_code` (200 by default) with `body`; `fail_with` raises a
    connection error instead. M52: `answers` gives one request (method, path) its own
    status and body, e.g. a subscription read back after a change."""

    status_code: int = 200
    body: dict[str, Any] = field(default_factory=lambda: {"data": {}})
    fail_with: type[httpx.TransportError] | None = None
    answers: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with is not None:
            raise self.fail_with("stub", request=request)
        answer = self.answers.get((request.method, request.url.path))
        if answer is not None:
            return httpx.Response(answer[0], json=answer[1])
        return httpx.Response(self.status_code, json=self.body)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def sent(self, index: int = -1) -> tuple[str, str, dict[str, Any] | None]:
        request = self.requests[index]
        body = json.loads(request.content) if request.content else None
        return request.method, request.url.path, body


def portal_session(url: str) -> dict[str, Any]:
    return {"data": {"id": "cpls_01", "urls": {"general": {"overview": url}}}}


def error(detail: str) -> dict[str, Any]:
    return {"error": {"type": "request_error", "code": "bad_request", "detail": detail}}
