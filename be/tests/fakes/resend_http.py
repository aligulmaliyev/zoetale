"""M50: an httpx transport stub for Resend's `POST /emails`.

Email tests run the real `ResendEmailSender` against `ResendHttpStub`, so the request, the
idempotency key, and error classification are exercised without network calls. Like
Resend, the stub keeps every idempotency key: the same key with the same body answers the
first email's id (no second email); with another body it answers 409
`invalid_idempotent_request`. `replies` scripts the next answers instead.
"""

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import SecretStr

from app.providers.resend_email import ResendEmailSender

Reply = httpx.Response | Callable[[httpx.Request], httpx.Response]
TEST_RESEND_KEY = "re_TestResendKey_0123456789abcdefABCDEF"


@dataclass
class ResendHttpStub:
    replies: list[Reply] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    # The emails Resend would deliver, by idempotency key: (id, body).
    delivered: dict[str, tuple[str, bytes]] = field(default_factory=dict)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.replies:
            reply = self.replies.pop(0)
            return reply(request) if callable(reply) else reply
        key = request.headers.get("Idempotency-Key", "")
        body = request.content
        if key in self.delivered:
            first_id, first_body = self.delivered[key]
            if first_body != body:
                return httpx.Response(
                    409,
                    json={
                        "statusCode": 409,
                        "name": "invalid_idempotent_request",
                        "message": "Same idempotency key used with a different request payload.",
                    },
                )
            return httpx.Response(200, json={"id": first_id})
        message_id = str(uuid.uuid4())
        self.delivered[key] = (message_id, body)
        return httpx.Response(200, json={"id": message_id})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def sender(self, api_key: str = TEST_RESEND_KEY) -> ResendEmailSender:
        return ResendEmailSender(
            api_key=SecretStr(api_key), timeout_seconds=5, http_client=self.client()
        )

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests]
