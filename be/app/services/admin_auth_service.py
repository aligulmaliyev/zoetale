"""The admin panel's sign-in (M40): an email and a password, then an authenticator code
once the admin has turned one on. The studio keeps Google sign-in.

- Every refusal of the password step is the same `invalid_credentials` after the same work
  (one scrypt verification, against a dummy hash when there is no real one), whether the
  email is unknown, the user is not an admin, disabled, has no password, is locked, or the
  password is wrong.
- `MAX_FAILURES` wrong passwords or codes lock the admin for `LOCK_DURATION`.
- One client address may make `MAX_ATTEMPTS_PER_ADDRESS` attempts per `ADDRESS_WINDOW`
  (429), counted in the database (`admin_sign_in_attempts`, a keyed hash of the address).
- With TOTP on, the password step answers a signed challenge (`CHALLENGE_LIFETIME`) for the
  code step. A challenge is valid only while the admin's last accepted step is still the
  one it carries, so the first successful code makes it useless (no replay); a password
  change ends it too.
- The TOTP secret is sealed with the envelope encryption, bound to the user.
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import SessionScope, UserRole, UserStatus
from app.db.models.admin_sign_in_attempt import AdminSignInAttempt
from app.db.models.user import User, UserSession
from app.errors import (
    ChallengeExpiredError,
    EncryptionNotConfiguredError,
    InvalidCodeError,
    InvalidCredentialsError,
    InvalidInputError,
    InvalidTransitionError,
    RateLimitedError,
    WrongPasswordError,
    seconds_until,
)
from app.security import passwords, totp
from app.security.envelope import MasterKeys, SealedSecret, open_sealed, seal
from app.security.redaction import register_secret
from app.services.admin_service import audit
from app.services.auth_service import NewSession, SessionLimits, normalize_email, start_session

MAX_FAILURES = 5
LOCK_DURATION = timedelta(minutes=15)
MAX_ATTEMPTS_PER_ADDRESS = 20
ADDRESS_WINDOW = timedelta(minutes=15)
CHALLENGE_LIFETIME = timedelta(minutes=5)
INVALID_CREDENTIALS = "Email or password is incorrect."


def _now() -> datetime:
    return datetime.now(UTC)


def register_password(password: str) -> None:
    """Mask a submitted password in every log line, error, and response (like API keys)."""
    register_secret(password, min_length=passwords.MIN_PASSWORD_LENGTH)


@dataclass(frozen=True)
class AdminSignIn:
    """The password step's outcome: a session, or the challenge for the code step."""

    new_session: NewSession | None = None
    challenge: str | None = None


# --- The per-address limit ------------------------------------------------------------------


async def count_attempt(session: AsyncSession, ip_hash: str, *, now: datetime) -> None:
    """429 past the address's limit; otherwise the attempt is recorded (committed with the
    attempt's outcome) and attempts older than the window are dropped."""
    since = now - ADDRESS_WINDOW
    recent, oldest = (
        await session.execute(
            select(func.count(), func.min(AdminSignInAttempt.created_at)).where(
                AdminSignInAttempt.ip_hash == ip_hash, AdminSignInAttempt.created_at >= since
            )
        )
    ).one()
    if (recent or 0) >= MAX_ATTEMPTS_PER_ADDRESS:
        raise RateLimitedError(
            "Too many sign-in attempts. Try again in a few minutes.",
            retry_after_seconds=seconds_until(oldest + ADDRESS_WINDOW, now) if oldest else None,
        )
    await session.execute(delete(AdminSignInAttempt).where(AdminSignInAttempt.created_at < since))
    session.add(AdminSignInAttempt(ip_hash=ip_hash, created_at=now))


# --- Lockout ----------------------------------------------------------------------------------


def _could_pass(user: User | None) -> bool:
    return (
        user is not None
        and user.role is UserRole.admin
        and user.status is UserStatus.active
        and user.password_hash is not None
    )


def is_locked(user: User, *, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


def _record_failure(user: User, *, now: datetime) -> None:
    user.failed_login_count += 1
    if user.failed_login_count >= MAX_FAILURES:
        user.locked_until = now + LOCK_DURATION
        user.failed_login_count = 0


def _record_success(user: User, *, now: datetime) -> None:
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now


# --- The challenge between the password and the code ------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str, key: bytes) -> str:
    return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def make_challenge(user: User, *, key: bytes, now: datetime) -> str:
    password_set_at = user.password_set_at.isoformat() if user.password_set_at else None
    payload = _b64(
        json.dumps(
            {
                "user": str(user.id),
                "expires": int((now + CHALLENGE_LIFETIME).timestamp()),
                "password_set_at": password_set_at,
                "last_step": user.totp_last_step,
                "nonce": secrets.token_urlsafe(8),
            },
            separators=(",", ":"),
        ).encode()
    )
    return f"{payload}.{_sign(payload, key)}"


@dataclass(frozen=True)
class _Challenge:
    user_id: uuid.UUID
    expires: int
    password_set_at: str | None
    last_step: int | None


def _read_challenge(challenge: str, *, key: bytes, now: datetime) -> _Challenge:
    payload, _, signature = challenge.partition(".")
    if not payload or not hmac.compare_digest(_sign(payload, key), signature):
        raise ChallengeExpiredError("Sign in again.")
    try:
        data = json.loads(_unb64(payload))
        read = _Challenge(
            user_id=uuid.UUID(str(data["user"])),
            expires=int(data["expires"]),
            password_set_at=data["password_set_at"],
            last_step=data["last_step"],
        )
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise ChallengeExpiredError("Sign in again.") from None
    if read.expires < now.timestamp():
        raise ChallengeExpiredError("Sign in again.")
    return read


# --- TOTP secrets -----------------------------------------------------------------------------


def _associated_data(user: User) -> bytes:
    return b"totp:" + user.id.bytes


def _seal_secret(user: User, secret: str, master_keys: MasterKeys) -> None:
    sealed = seal(secret, associated_data=_associated_data(user), master_keys=master_keys)
    user.totp_secret_ciphertext = sealed.ciphertext
    user.totp_nonce = sealed.nonce
    user.totp_wrapped_key = sealed.wrapped_data_key
    user.totp_master_key_id = sealed.master_key_id


def _open_secret(user: User, master_keys: MasterKeys | None) -> str:
    if (
        master_keys is None
        or user.totp_secret_ciphertext is None
        or user.totp_nonce is None
        or user.totp_wrapped_key is None
        or user.totp_master_key_id is None
    ):
        raise EncryptionNotConfiguredError(
            "The authenticator key cannot be read: ENCRYPTION_MASTER_KEYS is not set."
        )
    sealed = SealedSecret(
        ciphertext=user.totp_secret_ciphertext,
        nonce=user.totp_nonce,
        wrapped_data_key=user.totp_wrapped_key,
        master_key_id=user.totp_master_key_id,
    )
    return open_sealed(sealed, associated_data=_associated_data(user), master_keys=master_keys)


def clear_totp(user: User) -> None:
    user.totp_secret_ciphertext = None
    user.totp_nonce = None
    user.totp_wrapped_key = None
    user.totp_master_key_id = None
    user.totp_enabled_at = None
    user.totp_last_step = None


def _accept_code(user: User, code: str, master_keys: MasterKeys | None, *, now: datetime) -> bool:
    """Whether `code` is the admin's current code (and not one already used); a match
    records its step."""
    step = totp.matching_step(
        _open_secret(user, master_keys),
        code,
        unix_seconds=now.timestamp(),
        last_step=user.totp_last_step,
    )
    if step is None:
        return False
    user.totp_last_step = step
    return True


# --- Signing in -------------------------------------------------------------------------------


async def _admin_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == normalize_email(email)))


async def sign_in_with_password(
    session: AsyncSession,
    email: str,
    password: str,
    *,
    ip_hash: str,
    challenge_key: bytes,
    limits: SessionLimits,
    user_agent: str = "",
    now: datetime | None = None,
) -> AdminSignIn:
    """The password step; commits. A session, or a challenge when TOTP is on;
    `invalid_credentials` (401) for every refusal, 429 past the address's limit."""
    now = now or _now()
    register_password(password)
    await count_attempt(session, ip_hash, now=now)
    user = await _admin_by_email(session, email)
    candidate = user if _could_pass(user) else None
    is_usable = candidate is not None and not is_locked(candidate, now=now)
    stored = (
        candidate.password_hash
        if candidate is not None and is_usable and candidate.password_hash
        else passwords.dummy_hash()
    )
    is_correct = passwords.verify_password(password, stored)
    if candidate is None or not is_usable or not is_correct:
        if candidate is not None and is_usable:
            _record_failure(candidate, now=now)
        await session.commit()
        raise InvalidCredentialsError(INVALID_CREDENTIALS)
    if candidate.totp_enabled_at is not None:
        await session.commit()
        return AdminSignIn(challenge=make_challenge(candidate, key=challenge_key, now=now))
    _record_success(candidate, now=now)
    new_session = start_session(
        session, candidate, limits, user_agent, scope=SessionScope.admin, method="password"
    )
    await session.commit()
    return AdminSignIn(new_session=new_session)


async def sign_in_with_code(
    session: AsyncSession,
    challenge: str,
    code: str,
    *,
    ip_hash: str,
    challenge_key: bytes,
    master_keys: MasterKeys | None,
    limits: SessionLimits,
    user_agent: str = "",
    now: datetime | None = None,
) -> NewSession:
    """The code step; commits. A session; `challenge_expired` for an expired, forged, or
    already used challenge, `invalid_code` for a wrong code (counted towards the lockout)."""
    now = now or _now()
    await count_attempt(session, ip_hash, now=now)
    try:
        read = _read_challenge(challenge, key=challenge_key, now=now)
    except ChallengeExpiredError:
        await session.commit()
        raise
    user = await session.get(User, read.user_id)
    password_set_at = (
        user.password_set_at.isoformat() if user is not None and user.password_set_at else None
    )
    if (
        user is None
        or not _could_pass(user)
        or user.totp_enabled_at is None
        or password_set_at != read.password_set_at
        or user.totp_last_step != read.last_step
    ):
        await session.commit()
        raise ChallengeExpiredError("Sign in again.")
    if is_locked(user, now=now) or not _accept_code(user, code, master_keys, now=now):
        if not is_locked(user, now=now):
            _record_failure(user, now=now)
        await session.commit()
        raise InvalidCodeError("The code is incorrect.")
    _record_success(user, now=now)
    new_session = start_session(
        session, user, limits, user_agent, scope=SessionScope.admin, method="password_totp"
    )
    await session.commit()
    return new_session


# --- The Security page ------------------------------------------------------------------------


def _check_new_password(password: str) -> None:
    problem = passwords.password_problem(password)
    if problem is not None:
        raise InvalidInputError(problem, {"reason": "password_rule"})


def set_password(user: User, password: str, *, now: datetime | None = None) -> None:
    """A new password (its hash), the lockout cleared. The caller commits."""
    _check_new_password(password)
    user.password_hash = passwords.hash_password(password)
    user.password_set_at = now or _now()
    user.failed_login_count = 0
    user.locked_until = None


async def end_admin_sessions(
    session: AsyncSession, user: User, *, keep: uuid.UUID | None = None
) -> None:
    """End the user's admin-panel sessions (their app sessions stay), but `keep`."""
    query = delete(UserSession).where(
        UserSession.user_id == user.id, UserSession.scope == SessionScope.admin
    )
    if keep is not None:
        query = query.where(UserSession.id != keep)
    await session.execute(query)


async def _check_current_password(
    session: AsyncSession, user: User, password: str, *, now: datetime
) -> None:
    """422 `wrong_password` (counted towards the lockout) unless `password` is the admin's."""
    register_password(password)
    if user.password_hash is None or not passwords.verify_password(password, user.password_hash):
        _record_failure(user, now=now)
        await session.commit()
        raise WrongPasswordError("The current password is incorrect.")


async def change_password(
    session: AsyncSession,
    user: User,
    *,
    current_password: str | None,
    new_password: str,
    current_session_id: uuid.UUID,
    now: datetime | None = None,
) -> None:
    """Change (or, without one yet, set) the admin's password; commits. Every other admin
    session of the user ends. The current password is needed when one is set."""
    now = now or _now()
    register_password(new_password)
    if user.password_hash is not None:
        await _check_current_password(session, user, current_password or "", now=now)
    set_password(user, new_password, now=now)
    await end_admin_sessions(session, user, keep=current_session_id)
    audit(session, user, "admin.password_changed", target_type="user", target_id=user.id)
    await session.commit()


@dataclass(frozen=True)
class TotpSetup:
    secret: str
    otpauth_uri: str


async def set_up_totp(
    session: AsyncSession, user: User, master_keys: MasterKeys | None
) -> TotpSetup:
    """A new authenticator key, stored sealed and not yet turned on; commits. 409 once TOTP
    is on, or without master keys."""
    if user.totp_enabled_at is not None:
        raise InvalidTransitionError(
            "The authenticator code is already on. Turn it off first.",
            {"reason": "totp_already_enabled"},
        )
    if master_keys is None:
        raise EncryptionNotConfiguredError(
            "An authenticator key cannot be stored: ENCRYPTION_MASTER_KEYS is not set."
        )
    secret = totp.new_secret()
    _seal_secret(user, secret, master_keys)
    user.totp_last_step = None
    await session.commit()
    return TotpSetup(secret=secret, otpauth_uri=totp.provisioning_uri(secret, user.email or ""))


async def enable_totp(
    session: AsyncSession,
    user: User,
    code: str,
    master_keys: MasterKeys | None,
    *,
    now: datetime | None = None,
) -> None:
    """Turn TOTP on with a code from the key set up before; commits."""
    now = now or _now()
    if user.totp_enabled_at is not None:
        raise InvalidTransitionError(
            "The authenticator code is already on.", {"reason": "totp_already_enabled"}
        )
    if user.totp_secret_ciphertext is None:
        raise InvalidTransitionError(
            "Set up the authenticator key first.", {"reason": "totp_not_set_up"}
        )
    if not _accept_code(user, code, master_keys, now=now):
        raise InvalidCodeError("The code is incorrect.")
    user.totp_enabled_at = now
    audit(session, user, "admin.totp_enabled", target_type="user", target_id=user.id)
    await session.commit()


async def disable_totp(
    session: AsyncSession,
    user: User,
    *,
    password: str,
    code: str,
    master_keys: MasterKeys | None,
    now: datetime | None = None,
) -> None:
    """Turn TOTP off with the password and a current code; commits."""
    now = now or _now()
    if user.totp_enabled_at is None:
        raise InvalidTransitionError(
            "The authenticator code is not on.", {"reason": "totp_not_enabled"}
        )
    await _check_current_password(session, user, password, now=now)
    if not _accept_code(user, code, master_keys, now=now):
        _record_failure(user, now=now)
        await session.commit()
        raise InvalidCodeError("The code is incorrect.")
    clear_totp(user)
    audit(session, user, "admin.totp_disabled", target_type="user", target_id=user.id)
    await session.commit()


def must_set_up_totp(user: User, *, requires_totp: bool) -> bool:
    """ADMIN_REQUIRE_TOTP and the admin has not turned TOTP on: only the Security page."""
    return requires_totp and user.totp_enabled_at is None
