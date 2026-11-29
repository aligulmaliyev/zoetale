"""M50: one-click unsubscribe tokens (pure).

`base64url("{user}.{category}.{expires}")` + `.` + `base64url(HMAC-SHA256)`. The key is
derived from `SESSION_SECRET` for this one use, so a token can never pass as anything else.
Only Studio and Credits mail can be turned off, so only those tokens exist.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.db.enums import EmailCategory
from app.email.badges import can_turn_off

TOKEN_DAYS = 365
_KEY_LABEL = b"zoetale-email-unsubscribe-v1"
# Development without SESSION_SECRET: a key per process (tokens die with a restart).
_PROCESS_KEY = secrets.token_bytes(32)


class TokenError(ValueError):
    """A token that does not verify; `reason` is `invalid` or `expired`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class UnsubscribeToken:
    user_id: uuid.UUID
    category: EmailCategory
    expires_at: datetime


def token_key(session_secret: str) -> bytes:
    base = session_secret.encode() if session_secret else _PROCESS_KEY
    return hmac.new(base, _KEY_LABEL, hashlib.sha256).digest()


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(key: bytes, user_id: uuid.UUID, category: EmailCategory, *, now: datetime) -> str:
    if not can_turn_off(category):
        raise ValueError(f"{category.value} email cannot be turned off.")
    expires = int((now + timedelta(days=TOKEN_DAYS)).timestamp())
    body = f"{user_id}.{category.value}.{expires}".encode()
    signature = hmac.new(key, body, hashlib.sha256).digest()
    return f"{_encode(body)}.{_encode(signature)}"


def read_token(key: bytes, token: str, *, now: datetime) -> UnsubscribeToken:
    """The token's user and category; `TokenError` for anything forged, malformed, or old."""
    body_text, dot, signature_text = token.strip().partition(".")
    if not dot or not body_text or not signature_text or len(token) > 512:
        raise TokenError("invalid")
    try:
        body = _decode(body_text)
        signature = _decode(signature_text)
    except (binascii.Error, ValueError):
        raise TokenError("invalid") from None
    expected = hmac.new(key, body, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise TokenError("invalid")
    try:
        user_text, category_text, expires_text = body.decode().split(".")
        user_id = uuid.UUID(user_text)
        category = EmailCategory(category_text)
        expires_at = datetime.fromtimestamp(int(expires_text), tz=now.tzinfo)
    except (UnicodeDecodeError, ValueError):
        raise TokenError("invalid") from None
    if not can_turn_off(category):
        raise TokenError("invalid")
    if expires_at <= now:
        raise TokenError("expired")
    return UnsubscribeToken(user_id=user_id, category=category, expires_at=expires_at)
