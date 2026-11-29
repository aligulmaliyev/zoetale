"""Envelope encryption (AES-256-GCM data key per secret, wrapped with a master key)."""

import base64
import dataclasses

import pytest

from app.security.envelope import (
    KEY_BYTES,
    EnvelopeError,
    MasterKeys,
    SealedSecret,
    generate_master_key,
    open_sealed,
    rewrap,
    seal,
)

SECRET = "AIzaSyD-example-key-0123456789abcdefghi"  # noqa: S105 - a made-up key
AAD = b"user:1|key:2"


def _keys(active: str = "k1", **extra: str) -> MasterKeys:
    configured = {"k1": generate_master_key(), **extra}
    return MasterKeys.parse(",".join(f"{key}:{value}" for key, value in configured.items()), active)


def test_a_sealed_secret_opens_with_the_same_keys_and_context() -> None:
    keys = _keys()
    sealed = seal(SECRET, associated_data=AAD, master_keys=keys)

    assert open_sealed(sealed, associated_data=AAD, master_keys=keys) == SECRET
    assert sealed.master_key_id == "k1"


def test_nothing_stored_contains_the_plaintext() -> None:
    sealed = seal(SECRET, associated_data=AAD, master_keys=_keys())

    for part in (sealed.ciphertext, sealed.nonce, sealed.wrapped_data_key):
        assert SECRET.encode() not in part
        assert SECRET[-8:].encode() not in part


def test_every_seal_uses_a_new_data_key_and_nonce() -> None:
    keys = _keys()
    first = seal(SECRET, associated_data=AAD, master_keys=keys)
    second = seal(SECRET, associated_data=AAD, master_keys=keys)

    assert first.nonce != second.nonce
    assert first.ciphertext != second.ciphertext
    assert first.wrapped_data_key != second.wrapped_data_key


def test_a_secret_moved_to_another_row_does_not_open() -> None:
    keys = _keys()
    sealed = seal(SECRET, associated_data=AAD, master_keys=keys)

    with pytest.raises(EnvelopeError, match="could not be decrypted"):
        open_sealed(sealed, associated_data=b"user:9|key:2", master_keys=keys)


@pytest.mark.parametrize("field", ["ciphertext", "nonce", "wrapped_data_key"])
def test_tampering_is_detected(field: str) -> None:
    keys = _keys()
    sealed = seal(SECRET, associated_data=AAD, master_keys=keys)
    value = bytearray(getattr(sealed, field))
    value[-1] ^= 0x01
    parts: dict[str, bytes] = {
        "ciphertext": sealed.ciphertext,
        "nonce": sealed.nonce,
        "wrapped_data_key": sealed.wrapped_data_key,
        field: bytes(value),
    }
    tampered = SealedSecret(master_key_id=sealed.master_key_id, **parts)

    with pytest.raises(EnvelopeError):
        open_sealed(tampered, associated_data=AAD, master_keys=keys)


def test_another_master_key_cannot_open_it() -> None:
    sealed = seal(SECRET, associated_data=AAD, master_keys=_keys())

    with pytest.raises(EnvelopeError, match="could not be decrypted"):
        open_sealed(sealed, associated_data=AAD, master_keys=_keys())


def test_an_unknown_master_key_id_is_named() -> None:
    sealed = dataclasses.replace(
        seal(SECRET, associated_data=AAD, master_keys=_keys()), master_key_id="gone"
    )

    with pytest.raises(EnvelopeError, match="'gone'"):
        open_sealed(sealed, associated_data=AAD, master_keys=_keys())


def test_rotation_keeps_old_secrets_readable_and_rewraps_them() -> None:
    old_key = generate_master_key()
    before = MasterKeys.parse(f"k1:{old_key}", "k1")
    sealed = seal(SECRET, associated_data=AAD, master_keys=before)
    after = MasterKeys.parse(f"k1:{old_key},k2:{generate_master_key()}", "k2")

    assert open_sealed(sealed, associated_data=AAD, master_keys=after) == SECRET
    moved = rewrap(sealed, associated_data=AAD, master_keys=after)
    assert moved.master_key_id == "k2" and moved.ciphertext == sealed.ciphertext
    only_new = MasterKeys(keys={"k2": after.keys["k2"]}, active_id="k2")
    assert open_sealed(moved, associated_data=AAD, master_keys=only_new) == SECRET


def test_a_generated_master_key_is_32_bytes() -> None:
    assert len(base64.b64decode(generate_master_key())) == KEY_BYTES


@pytest.mark.parametrize(
    ("configured", "active", "message"),
    [
        ("", "k1", "empty"),
        ("k1", "k1", "pairs"),
        ("bad id:AAAA", "bad id", "pairs"),
        ("k1:not base64!", "k1", "not valid base64"),
        (f"k1:{base64.b64encode(b'short').decode()}", "k1", "32 bytes"),
        (f"k1:{generate_master_key()}", "k2", "ENCRYPTION_ACTIVE_KEY_ID"),
        (f"k1:{generate_master_key()},k1:{generate_master_key()}", "k1", "twice"),
    ],
)
def test_bad_master_key_settings_are_explained(configured: str, active: str, message: str) -> None:
    with pytest.raises(EnvelopeError, match=message) as raised:
        MasterKeys.parse(configured, active)

    for item in configured.split(","):
        _, _, value = item.partition(":")
        if len(value) > 8:
            assert value not in str(raised.value)


def test_url_safe_base64_without_padding_is_accepted() -> None:
    raw = bytes(range(32))
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")

    assert MasterKeys.parse(f"k1:{encoded}", "k1").keys["k1"] == raw


def test_sealed_secret_fields_are_bytes() -> None:
    sealed = seal(SECRET, associated_data=AAD, master_keys=_keys())

    assert isinstance(sealed, SealedSecret)
    assert all(
        isinstance(part, bytes)
        for part in (sealed.ciphertext, sealed.nonce, sealed.wrapped_data_key)
    )
