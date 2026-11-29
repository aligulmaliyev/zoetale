"""Envelope encryption of user secrets (CLAUDE.md §5 "Gemini key"), pure functions.

Each secret gets its own random 256-bit data key; the secret is encrypted with it
(AES-256-GCM, a random 96-bit nonce), and the data key is encrypted ("wrapped") with a
master key from config (AES-256-GCM again). Only the ciphertext, its nonce, the wrapped
data key, and the master key's id are stored; master keys never reach the database.

Both encryptions bind `associated_data` (e.g. the owner and the row id), so a ciphertext
copied to another row or user fails to decrypt instead of revealing someone else's key.
Several master keys may be configured (rotation): new secrets use the active one, old
secrets decrypt with the one they name.
"""

import base64
import binascii
import os
import re
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
_KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class EnvelopeError(Exception):
    """A secret cannot be sealed or opened (bad config, unknown or wrong key, tampering).
    The message never contains key material."""


@dataclass(frozen=True)
class MasterKeys:
    """ENCRYPTION_MASTER_KEYS (`id:base64-key,...`) and ENCRYPTION_ACTIVE_KEY_ID."""

    keys: dict[str, bytes]
    active_id: str

    @classmethod
    def parse(cls, configured: str, active_id: str) -> "MasterKeys":
        """Raises `EnvelopeError` naming what is wrong (never a key's value)."""
        keys: dict[str, bytes] = {}
        for item in (part.strip() for part in configured.split(",")):
            if not item:
                continue
            key_id, separator, encoded = item.partition(":")
            key_id = key_id.strip()
            if not separator or not _KEY_ID_PATTERN.match(key_id):
                raise EnvelopeError(
                    "ENCRYPTION_MASTER_KEYS must be 'id:base64-key' pairs separated by commas; "
                    "an id has 1-32 letters, digits, '-' or '_'."
                )
            if key_id in keys:
                raise EnvelopeError(f"ENCRYPTION_MASTER_KEYS names '{key_id}' twice.")
            keys[key_id] = _decode_key(key_id, encoded.strip())
        if not keys:
            raise EnvelopeError("ENCRYPTION_MASTER_KEYS is empty.")
        if active_id not in keys:
            raise EnvelopeError(
                "ENCRYPTION_ACTIVE_KEY_ID must name one of the ids in ENCRYPTION_MASTER_KEYS."
            )
        return cls(keys=keys, active_id=active_id)


def _decode_key(key_id: str, encoded: str) -> bytes:
    try:
        key = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise EnvelopeError(f"Master key '{key_id}' is not valid base64.") from None
    if len(key) != KEY_BYTES:
        raise EnvelopeError(f"Master key '{key_id}' must be {KEY_BYTES} bytes (base64 of 32).")
    return key


def generate_master_key() -> str:
    """A new master key, base64 (for setting up ENCRYPTION_MASTER_KEYS)."""
    return base64.b64encode(os.urandom(KEY_BYTES)).decode()


@dataclass(frozen=True)
class SealedSecret:
    ciphertext: bytes
    nonce: bytes
    # The data key's own nonce followed by the wrapped data key.
    wrapped_data_key: bytes
    master_key_id: str


def seal(plaintext: str, *, associated_data: bytes, master_keys: MasterKeys) -> SealedSecret:
    data_key = AESGCM.generate_key(bit_length=KEY_BYTES * 8)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext.encode(), associated_data)
    wrap_nonce = os.urandom(NONCE_BYTES)
    master = master_keys.keys[master_keys.active_id]
    wrapped = AESGCM(master).encrypt(wrap_nonce, data_key, associated_data)
    return SealedSecret(
        ciphertext=ciphertext,
        nonce=nonce,
        wrapped_data_key=wrap_nonce + wrapped,
        master_key_id=master_keys.active_id,
    )


def open_sealed(sealed: SealedSecret, *, associated_data: bytes, master_keys: MasterKeys) -> str:
    """The plaintext; `EnvelopeError` for an unknown master key or any tampering."""
    master = master_keys.keys.get(sealed.master_key_id)
    if master is None:
        raise EnvelopeError(
            f"The master key '{sealed.master_key_id}' this secret was sealed with is not "
            "configured (ENCRYPTION_MASTER_KEYS)."
        )
    wrap_nonce, wrapped = (
        sealed.wrapped_data_key[:NONCE_BYTES],
        sealed.wrapped_data_key[NONCE_BYTES:],
    )
    try:
        data_key = AESGCM(master).decrypt(wrap_nonce, wrapped, associated_data)
        plaintext = AESGCM(data_key).decrypt(sealed.nonce, sealed.ciphertext, associated_data)
    except (InvalidTag, ValueError):
        raise EnvelopeError("The secret could not be decrypted (wrong key or tampered).") from None
    return plaintext.decode()


def rewrap(
    sealed: SealedSecret, *, associated_data: bytes, master_keys: MasterKeys
) -> SealedSecret:
    """The same secret wrapped with the active master key (rotation); the data key and
    the ciphertext stay."""
    if sealed.master_key_id == master_keys.active_id:
        return sealed
    master = master_keys.keys.get(sealed.master_key_id)
    if master is None:
        raise EnvelopeError(f"The master key '{sealed.master_key_id}' is not configured.")
    try:
        data_key = AESGCM(master).decrypt(
            sealed.wrapped_data_key[:NONCE_BYTES],
            sealed.wrapped_data_key[NONCE_BYTES:],
            associated_data,
        )
    except (InvalidTag, ValueError):
        raise EnvelopeError("The secret could not be decrypted (wrong key or tampered).") from None
    wrap_nonce = os.urandom(NONCE_BYTES)
    active = master_keys.keys[master_keys.active_id]
    return SealedSecret(
        ciphertext=sealed.ciphertext,
        nonce=sealed.nonce,
        wrapped_data_key=wrap_nonce + AESGCM(active).encrypt(wrap_nonce, data_key, associated_data),
        master_key_id=master_keys.active_id,
    )
