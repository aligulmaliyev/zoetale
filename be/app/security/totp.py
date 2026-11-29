"""Time-based one-time passwords (RFC 6238, M40), pure functions.

HMAC-SHA1, 6 digits, a 30-second step, the step before and after accepted. The caller
keeps the last step it accepted and passes it back, so a code is accepted once: only a
step later than `last_step` matches.
"""

import base64
import hashlib
import hmac
import os
import re
import struct
from urllib.parse import quote, urlencode

DIGITS = 6
STEP_SECONDS = 30
WINDOW = 1
SECRET_BYTES = 20
ISSUER = "Zoetale Admin"
_CODE = re.compile(r"^\d{6}$")


def new_secret() -> str:
    """A random secret in base32 without padding (32 characters)."""
    return base64.b32encode(os.urandom(SECRET_BYTES)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    cleaned = secret.replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def step_at(unix_seconds: float) -> int:
    return int(unix_seconds // STEP_SECONDS)


def hotp(key: bytes, counter: int, *, digits: int = DIGITS, digest: str = "sha1") -> str:
    """RFC 4226: the code for one counter value (RFC 6238 also uses SHA-256 and SHA-512 in
    its test vectors; the app uses SHA-1)."""
    mac = hmac.new(key, struct.pack(">Q", counter), getattr(hashlib, digest)).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**digits).zfill(digits)


def code_at(secret: str, unix_seconds: float) -> str:
    return hotp(_key(secret), step_at(unix_seconds))


def normalize_code(code: str) -> str:
    """A typed or pasted code without spaces or dashes."""
    return re.sub(r"[\s-]", "", code)


def matching_step(
    secret: str, code: str, *, unix_seconds: float, last_step: int | None
) -> int | None:
    """The step `code` belongs to (now, or one step before or after), if that step is
    later than `last_step`; None otherwise."""
    code = normalize_code(code)
    if not _CODE.match(code):
        return None
    key = _key(secret)
    now = step_at(unix_seconds)
    for step in range(now - WINDOW, now + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(hotp(key, step), code):
            return step
    return None


def grouped(secret: str) -> list[str]:
    """The secret in groups of four, as the Security page shows it."""
    return [secret[index : index + 4] for index in range(0, len(secret), 4)]


def provisioning_uri(secret: str, email: str) -> str:
    """The `otpauth://` link authenticator apps read (and QR codes carry)."""
    label = quote(f"{ISSUER}:{email}")
    query = urlencode(
        {
            "secret": secret,
            "issuer": ISSUER,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": STEP_SECONDS,
        },
        quote_via=quote,
    )
    return f"otpauth://totp/{label}?{query}"
