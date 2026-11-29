"""M41: every request gets an id (`X-Request-ID`) that is in every log line it writes, in its
response's header, and in every error body (`details.request_id`), so a person can quote it.

A pure ASGI middleware, the outermost one: an incoming id is kept when it looks like one
(a proxy or the browser may send it), otherwise a short one is made. It also answers 503
`unavailable` for new requests once the server has started shutting down
(`app.state.is_shutting_down`, set by the lifespan).
"""

import json
import re
import secrets

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_config import REQUEST_ID_HEADER, log_context
from app.services.sign_in_history import request_country

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
SHUTDOWN_RETRY_AFTER_SECONDS = 5


def request_id_from(headers: list[tuple[bytes, bytes]]) -> str:
    """The incoming `X-Request-ID` when it is a safe id, otherwise a new 12-character one."""
    for name, value in headers:
        if name.lower() == REQUEST_ID_HEADER.lower().encode():
            candidate = value.decode("latin-1")
            if _VALID_ID.match(candidate):
                return candidate
    return secrets.token_hex(6)


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = request_id_from(scope.get("headers", []))
        scope.setdefault("state", {})["request_id"] = request_id
        header = (REQUEST_ID_HEADER.encode(), request_id.encode())

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != header[0].lower()
                ]
                message = {**message, "headers": [*headers, header]}
            await send(message)

        country = next(
            (
                value.decode("latin-1")
                for name, value in scope.get("headers", [])
                if name.lower() == b"cf-ipcountry"
            ),
            None,
        )
        with log_context(request_id=request_id), request_country(country):
            starlette_app = scope.get("app")
            state = getattr(starlette_app, "state", None)
            if getattr(state, "is_shutting_down", False):
                await _send_unavailable(send_with_id, request_id)
                return
            await self.app(scope, receive, send_with_id)


async def _send_unavailable(send: Send, request_id: str) -> None:
    body = json.dumps(
        {
            "error": {
                "code": "unavailable",
                "message": "Zoetale is restarting. Try again in a moment.",
                "details": {"request_id": request_id},
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 503,
            "headers": [
                (b"content-type", b"application/json"),
                (b"retry-after", str(SHUTDOWN_RETRY_AFTER_SECONDS).encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
