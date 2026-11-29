"""M40: admin passwords (scrypt) and authenticator codes (RFC 6238), pure functions."""

import base64
import re
from urllib.parse import parse_qs, urlparse

import pytest

from app.security import passwords, totp

# --- Passwords ------------------------------------------------------------------------------


def test_a_hash_verifies_its_password_and_no_other() -> None:
    stored = passwords.hash_password("correct horse battery")
    assert passwords.verify_password("correct horse battery", stored)
    assert not passwords.verify_password("correct horse batterY", stored)
    assert not passwords.verify_password("", stored)


def test_the_hash_format_and_a_random_salt() -> None:
    first = passwords.hash_password("same password here")
    second = passwords.hash_password("same password here")
    assert first != second
    scheme, n, r, p, salt, key = first.split("$")
    assert (scheme, n, r, p) == ("scrypt", str(2**15), "8", "1")
    assert len(base64.b64decode(salt)) == 16
    assert len(base64.b64decode(key)) == 32
    assert "same password" not in first


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "plain text",
        "scrypt$16384$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA",
        "bcrypt$2b$12$abcdefghijklmnopqrstuv",
        "scrypt$32768$8$1$not base64!$also not",
    ],
)
def test_a_malformed_or_foreign_hash_never_verifies(stored: str) -> None:
    assert not passwords.verify_password("anything at all", stored)


def test_the_dummy_hash_is_made_once_and_matches_nothing() -> None:
    assert passwords.dummy_hash() is passwords.dummy_hash()
    assert not passwords.verify_password("", passwords.dummy_hash())


@pytest.mark.parametrize(
    ("password", "is_ok"),
    [("x" * 11, False), ("x" * 12, True), ("x" * 128, True), ("x" * 129, False)],
)
def test_the_password_rule(password: str, is_ok: bool) -> None:
    assert (passwords.password_problem(password) is None) is is_ok


# --- RFC 6238 test vectors (Appendix B: 8 digits, one seed per hash) ---------------------------

_SEEDS = {
    "sha1": b"12345678901234567890",
    "sha256": b"12345678901234567890123456789012",
    "sha512": b"1234567890123456789012345678901234567890123456789012345678901234",
}
_VECTORS = [
    (59, {"sha1": "94287082", "sha256": "46119246", "sha512": "90693936"}),
    (1111111109, {"sha1": "07081804", "sha256": "68084774", "sha512": "25091201"}),
    (1111111111, {"sha1": "14050471", "sha256": "67062674", "sha512": "99943326"}),
    (1234567890, {"sha1": "89005924", "sha256": "91819424", "sha512": "93441116"}),
    (2000000000, {"sha1": "69279037", "sha256": "90698825", "sha512": "38618901"}),
    (20000000000, {"sha1": "65353130", "sha256": "77737706", "sha512": "47863826"}),
]


@pytest.mark.parametrize(("unix_seconds", "codes"), _VECTORS)
@pytest.mark.parametrize("digest", ["sha1", "sha256", "sha512"])
def test_rfc_6238_vectors(unix_seconds: int, codes: dict[str, str], digest: str) -> None:
    step = totp.step_at(unix_seconds)
    assert totp.hotp(_SEEDS[digest], step, digits=8, digest=digest) == codes[digest]


def _secret() -> str:
    return base64.b32encode(_SEEDS["sha1"]).decode().rstrip("=")


def test_six_digit_codes_are_the_vectors_last_six() -> None:
    assert totp.code_at(_secret(), 59) == "287082"
    assert totp.code_at(_secret(), 1111111109) == "081804"


def test_the_step_before_and_after_are_accepted_but_no_further() -> None:
    now = 1_111_111_111.0
    step = totp.step_at(now)
    for offset, expected in [(-30, step - 1), (0, step), (30, step + 1)]:
        code = totp.code_at(_secret(), now + offset)
        assert totp.matching_step(_secret(), code, unix_seconds=now, last_step=None) == expected
    for offset in (-60, 60):
        code = totp.code_at(_secret(), now + offset)
        assert totp.matching_step(_secret(), code, unix_seconds=now, last_step=None) is None


def test_a_code_is_accepted_once() -> None:
    now = 1_234_567_890.0
    code = totp.code_at(_secret(), now)
    step = totp.matching_step(_secret(), code, unix_seconds=now, last_step=None)
    assert step == totp.step_at(now)
    assert totp.matching_step(_secret(), code, unix_seconds=now, last_step=step) is None
    # An older code is refused once a later one was used.
    earlier = totp.code_at(_secret(), now - 30)
    assert totp.matching_step(_secret(), earlier, unix_seconds=now, last_step=step) is None


@pytest.mark.parametrize("typed", ["{code}", " {a} {b} ", "{a}-{b}"])
def test_pasted_codes_with_spaces_or_a_dash(typed: str) -> None:
    now = 2_000_000_000.0
    code = totp.code_at(_secret(), now)
    text = typed.format(code=code, a=code[:3], b=code[3:])
    assert totp.matching_step(_secret(), text, unix_seconds=now, last_step=None) is not None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef"])
def test_malformed_codes_never_match(code: str) -> None:
    assert totp.matching_step(_secret(), code, unix_seconds=59, last_step=None) is None


def test_new_secrets_groups_and_the_otpauth_link() -> None:
    secret = totp.new_secret()
    assert re.fullmatch(r"[A-Z2-7]{32}", secret)
    assert secret != totp.new_secret()
    groups = totp.grouped(secret)
    assert len(groups) == 8 and all(len(group) == 4 for group in groups)
    assert "".join(groups) == secret

    uri = urlparse(totp.provisioning_uri(secret, "root@example.com"))
    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert uri.path == "/Zoetale%20Admin%3Aroot%40example.com"
    assert parse_qs(uri.query) == {
        "secret": [secret],
        "issuer": ["Zoetale Admin"],
        "algorithm": ["SHA1"],
        "digits": ["6"],
        "period": ["30"],
    }
