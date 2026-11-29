"""Admin passwords (M40): scrypt from the standard library, pure functions.

A hash is stored as `scrypt$N$r$p$salt$key` (salt and key in base64): N=2^15, r=8, p=1, a
16-byte random salt, a 32-byte key. Verifying compares in constant time; a hash in another
format, or made with other parameters, never verifies. The password itself is never
stored, logged, or returned.
"""

import base64
import binascii
import hashlib
import hmac
import os
from functools import cache

SCHEME = "scrypt"
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32
# N=2^15 with r=8 needs 32 MiB (128 * r * N): exactly hashlib's default limit, which it
# refuses; this leaves room.
_MAX_MEMORY = 64 * 1024 * 1024
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=_MAX_MEMORY,
        dklen=KEY_BYTES,
    )


def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    key = _derive(password, salt)
    encoded_salt = base64.b64encode(salt).decode()
    encoded_key = base64.b64encode(key).decode()
    return f"{SCHEME}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${encoded_salt}${encoded_key}"


def verify_password(password: str, stored: str) -> bool:
    """Whether `password` matches `stored`; always derives one key, so a malformed hash
    costs the same as a wrong password."""
    parts = stored.split("$")
    salt = b"\0" * SALT_BYTES
    expected = b""
    if (
        len(parts) == 6
        and parts[0] == SCHEME
        and parts[1:4]
        == [
            str(SCRYPT_N),
            str(SCRYPT_R),
            str(SCRYPT_P),
        ]
    ):
        try:
            salt = base64.b64decode(parts[4], validate=True)
            expected = base64.b64decode(parts[5], validate=True)
        except (binascii.Error, ValueError):
            salt, expected = b"\0" * SALT_BYTES, b""
    actual = _derive(password, salt)
    return len(expected) == KEY_BYTES and hmac.compare_digest(actual, expected)


@cache
def dummy_hash() -> str:
    """A hash no password is known for: verified against when there is no real one, so
    every refusal does the same work."""
    return hash_password(base64.b64encode(os.urandom(24)).decode())


def password_problem(password: str) -> str | None:
    """Why `password` cannot be used, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"The password must have at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"The password must have at most {MAX_PASSWORD_LENGTH} characters."
    return None
