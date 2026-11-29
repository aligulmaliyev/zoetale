# ruff: noqa: S105, S106 - made-up passwords
"""M40: the admin panel's sign-in with an email, a password, and an authenticator code.

- every refusal of the password step is the same answer after the same work (one scrypt
  derivation): an unknown email, a non-admin, a disabled admin, an admin without a
  password, a locked admin, a wrong password;
- 5 failures lock the admin for 15 minutes; 20 attempts per address per 15 minutes;
- TOTP: set up, confirmed, then required at sign-in; a used code is refused; the
  challenge expires and cannot be replayed;
- a password change ends the other admin sessions;
- ADMIN_REQUIRE_TOTP limits a session to the Security page;
- the recovery script.
"""

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import SessionScope, UserRole, UserStatus
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.admin_sign_in_attempt import AdminSignInAttempt
from app.db.models.user import User, UserSession
from app.errors import ChallengeExpiredError
from app.security import passwords, totp
from app.services import admin_auth_service
from app.services.auth_service import SessionLimits
from scripts import set_admin_password
from tests.accounts import MASTER_KEYS
from tests.integration.test_auth import ALLOWED, FakeIdentityProvider, _client, _settings

ADMIN = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"
PASSWORD = "correct horse battery staple"
ORIGIN = {"Origin": ADMIN_ORIGIN}


def _admin_settings(**changes: object) -> Settings:
    defaults: dict[str, object] = {
        "allowed_emails": [ALLOWED, ADMIN],
        "admin_public_base_url": ADMIN_ORIGIN,
        "encryption_master_keys": MASTER_KEYS,
        "encryption_active_key_id": "k1",
        "admin_require_totp": False,
    }
    return _settings(**{**defaults, **changes})


def _user(email: str, *, role: UserRole = UserRole.admin, password: str | None = PASSWORD) -> User:
    user = User(email=email, display_name=email.split("@")[0], role=role, acknowledgements=[])
    if password is not None:
        admin_auth_service.set_password(user, password)
    return user


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    user = _user(ADMIN)
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.fixture
async def api(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with _client(db_session, _admin_settings(), FakeIdentityProvider()) as client:
        yield client


async def _login(api: AsyncClient, email: str = ADMIN, password: str = PASSWORD) -> Response:
    return await api.post(
        "/auth/admin/login", json={"email": email, "password": password}, headers=ORIGIN
    )


def _headers(api: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": api.cookies["admin_csrf"], **ORIGIN}


async def _admin_sessions(db_session: AsyncSession, user: User) -> int:
    count = await db_session.scalar(
        select(func.count())
        .select_from(UserSession)
        .where(UserSession.user_id == user.id, UserSession.scope == SessionScope.admin)
    )
    return count or 0


# --- Password sign-in ---------------------------------------------------------------------------


async def test_an_admin_signs_in_with_email_and_password(api: AsyncClient, admin: User) -> None:
    response = await _login(api, email="Root@Example.com")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totp_required"] is False and body["challenge"] is None
    assert body["me"]["email"] == ADMIN and body["me"]["must_set_up_totp"] is False
    assert api.cookies.get("admin_session") and not api.cookies.get("session")
    assert (await api.get("/admin/overview")).status_code == 200
    assert (await api.get("/auth/admin/me")).json()["email"] == ADMIN


async def test_sign_in_needs_the_admin_origin(api: AsyncClient, admin: User) -> None:
    response = await api.post(
        "/auth/admin/login",
        json={"email": ADMIN, "password": PASSWORD},
        headers={"Origin": "http://app.test"},
    )
    assert response.status_code == 403
    assert not api.cookies.get("admin_session")


async def _refused_case(db_session: AsyncSession, case: str) -> tuple[str, str]:
    """The email and password to try for each refusal."""
    if case == "unknown email":
        return "nobody@example.com", PASSWORD
    if case == "not an admin":
        db_session.add(_user(ALLOWED, role=UserRole.user))
        await db_session.flush()
        return ALLOWED, PASSWORD
    admin = _user(ADMIN, password=None if case == "no password" else PASSWORD)
    if case == "disabled":
        admin.status = UserStatus.disabled
    if case == "locked":
        admin.locked_until = datetime.now(UTC) + timedelta(minutes=10)
    db_session.add(admin)
    await db_session.flush()
    return ADMIN, "a wrong password!" if case == "wrong password" else PASSWORD


@pytest.mark.parametrize(
    "case",
    ["unknown email", "not an admin", "disabled", "no password", "locked", "wrong password"],
)
async def test_every_refusal_is_the_same_answer_after_the_same_work(
    api: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    email, password = await _refused_case(db_session, case)
    passwords.dummy_hash()  # made once per process, before the count starts
    derivations: list[int] = []
    real_derive = passwords._derive

    def counting_derive(password: str, salt: bytes) -> bytes:
        derivations.append(1)
        return real_derive(password, salt)

    monkeypatch.setattr(passwords, "_derive", counting_derive)

    response = await _login(api, email, password)

    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "invalid_credentials",
            "message": "Email or password is incorrect.",
            "details": {"request_id": response.headers["X-Request-ID"]},
        }
    }
    assert len(derivations) == 1
    assert not api.cookies.get("admin_session")


async def test_five_failures_lock_the_admin_for_fifteen_minutes(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    for _ in range(4):
        assert (await _login(api, password="not the password")).status_code == 401
    await db_session.refresh(admin)
    assert admin.failed_login_count == 4 and admin.locked_until is None

    started = datetime.now(UTC)
    assert (await _login(api, password="not the password")).status_code == 401
    await db_session.refresh(admin)
    assert admin.locked_until is not None
    assert timedelta(minutes=14) < admin.locked_until - started <= timedelta(minutes=15, seconds=5)

    # Locked: even the right password gets the same answer.
    locked = await _login(api)
    assert locked.status_code == 401 and locked.json()["error"]["code"] == "invalid_credentials"

    # Fifteen minutes later it works again, and the count starts over.
    admin.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.flush()
    assert (await _login(api)).status_code == 200
    await db_session.refresh(admin)
    assert admin.failed_login_count == 0 and admin.locked_until is None


async def test_a_success_resets_the_failure_count(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    for _ in range(3):
        await _login(api, password="not the password")
    assert (await _login(api)).status_code == 200
    await db_session.refresh(admin)
    assert admin.failed_login_count == 0


async def test_twenty_attempts_per_address_per_fifteen_minutes(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    for _ in range(20):
        assert (await _login(api, "nobody@example.com")).status_code == 401
    limited = await _login(api)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    # The code step counts too.
    code_step = await api.post(
        "/auth/admin/login/totp", json={"challenge": "x.y", "code": "123456"}, headers=ORIGIN
    )
    assert code_step.status_code == 429

    # Attempts older than the window no longer count.
    await db_session.execute(
        update(AdminSignInAttempt).values(created_at=datetime.now(UTC) - timedelta(minutes=16))
    )
    assert (await _login(api)).status_code == 200
    # The address is stored only as a keyed hash.
    hashes = (await db_session.scalars(select(AdminSignInAttempt.ip_hash))).all()
    assert hashes and all("127.0.0.1" not in value for value in hashes)


# --- Authenticator codes ------------------------------------------------------------------------


async def _turn_on_totp(api: AsyncClient) -> str:
    """Sign in, set up a key, and confirm it with the current code; the secret."""
    assert (await _login(api)).status_code == 200
    setup = await api.post("/auth/admin/totp/setup", headers=_headers(api))
    assert setup.status_code == 200, setup.text
    body = setup.json()
    assert "".join(body["secret_groups"]) == body["secret"]
    assert body["otpauth_uri"].startswith("otpauth://totp/Zoetale%20Admin%3Aroot%40example.com?")
    code = totp.code_at(body["secret"], time.time())
    enabled = await api.post("/auth/admin/totp/enable", json={"code": code}, headers=_headers(api))
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["is_totp_enabled"] is True
    await api.post("/auth/admin/logout", headers=_headers(api))
    return str(body["secret"])


async def test_with_totp_on_the_password_step_asks_for_a_code(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    secret = await _turn_on_totp(api)
    await db_session.refresh(admin)
    assert admin.totp_secret_ciphertext is not None
    assert secret.encode() not in admin.totp_secret_ciphertext

    step_one = await _login(api)
    assert step_one.status_code == 200
    body = step_one.json()
    assert body["totp_required"] is True and body["me"] is None
    assert not api.cookies.get("admin_session")
    assert (await api.get("/admin/overview")).status_code == 404

    wrong = await api.post(
        "/auth/admin/login/totp",
        json={"challenge": body["challenge"], "code": "000000"},
        headers=ORIGIN,
    )
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "invalid_code"

    # The next step's code (the window allows one step after now), pasted with a space.
    code = totp.code_at(secret, time.time() + 30)
    signed_in = await api.post(
        "/auth/admin/login/totp",
        json={"challenge": body["challenge"], "code": f"{code[:3]} {code[3:]}"},
        headers=ORIGIN,
    )
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["email"] == ADMIN
    assert (await api.get("/admin/overview")).status_code == 200

    # The same challenge cannot be used again (its step is behind now).
    replayed = await api.post(
        "/auth/admin/login/totp",
        json={"challenge": body["challenge"], "code": totp.code_at(secret, time.time())},
        headers=ORIGIN,
    )
    assert replayed.status_code == 401
    assert replayed.json()["error"]["code"] == "challenge_expired"

    # A new challenge with the code already used is refused.
    again = (await _login(api)).json()
    reused = await api.post(
        "/auth/admin/login/totp",
        json={"challenge": again["challenge"], "code": code},
        headers=ORIGIN,
    )
    assert reused.status_code == 401 and reused.json()["error"]["code"] == "invalid_code"


async def test_a_forged_challenge_is_refused(api: AsyncClient, admin: User) -> None:
    await _turn_on_totp(api)
    challenge = (await _login(api)).json()["challenge"]
    payload, signature = challenge.split(".")
    forged = await api.post(
        "/auth/admin/login/totp",
        json={"challenge": f"{payload}x.{signature}", "code": "123456"},
        headers=ORIGIN,
    )
    assert forged.status_code == 401
    assert forged.json()["error"]["code"] == "challenge_expired"


async def test_the_challenge_expires_after_five_minutes(
    db_session: AsyncSession, admin: User
) -> None:
    master_keys = _admin_settings().master_keys()
    secret = (await admin_auth_service.set_up_totp(db_session, admin, master_keys)).secret
    admin.totp_enabled_at = datetime.now(UTC)
    await db_session.flush()
    issued = datetime.now(UTC)
    limits = SessionLimits(max_age=timedelta(hours=12), idle=timedelta(minutes=60))
    outcome = await admin_auth_service.sign_in_with_password(
        db_session,
        ADMIN,
        PASSWORD,
        ip_hash="test",
        challenge_key=b"key",
        limits=limits,
        now=issued,
    )
    assert outcome.challenge is not None

    later = issued + timedelta(minutes=5, seconds=1)
    with pytest.raises(ChallengeExpiredError):
        await admin_auth_service.sign_in_with_code(
            db_session,
            outcome.challenge,
            totp.code_at(secret, later.timestamp()),
            ip_hash="test",
            challenge_key=b"key",
            master_keys=master_keys,
            limits=limits,
            now=later,
        )
    # Signed with another key: refused too.
    with pytest.raises(ChallengeExpiredError):
        await admin_auth_service.sign_in_with_code(
            db_session,
            outcome.challenge,
            totp.code_at(secret, issued.timestamp()),
            ip_hash="test",
            challenge_key=b"another key",
            master_keys=master_keys,
            limits=limits,
            now=issued,
        )


async def test_wrong_codes_count_towards_the_lockout(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    await _turn_on_totp(api)
    for _ in range(5):
        challenge = (await _login(api)).json()["challenge"]
        refused = await api.post(
            "/auth/admin/login/totp",
            json={"challenge": challenge, "code": "000000"},
            headers=ORIGIN,
        )
        assert refused.status_code == 401
    await db_session.refresh(admin)
    assert admin.locked_until is not None
    assert (await _login(api)).json()["error"]["code"] == "invalid_credentials"


async def test_turning_totp_off_needs_the_password_and_a_code(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    secret = await _turn_on_totp(api)
    challenge = (await _login(api)).json()["challenge"]
    await api.post(
        "/auth/admin/login/totp",
        json={"challenge": challenge, "code": totp.code_at(secret, time.time() + 30)},
        headers=ORIGIN,
    )
    wrong_password = await api.post(
        "/auth/admin/totp/disable",
        json={"password": "not the password", "code": "123456"},
        headers=_headers(api),
    )
    assert wrong_password.status_code == 422
    assert wrong_password.json()["error"]["code"] == "wrong_password"

    # A setup while it is on is refused.
    assert (await api.post("/auth/admin/totp/setup", headers=_headers(api))).status_code == 409

    # The used code (step + 1) cannot turn it off; the one after can.
    off = await api.post(
        "/auth/admin/totp/disable",
        json={"password": PASSWORD, "code": totp.code_at(secret, time.time() + 30)},
        headers=_headers(api),
    )
    assert off.status_code == 401
    await db_session.execute(update(User).where(User.id == admin.id).values(totp_last_step=0))
    off = await api.post(
        "/auth/admin/totp/disable",
        json={"password": PASSWORD, "code": totp.code_at(secret, time.time())},
        headers=_headers(api),
    )
    assert off.status_code == 200, off.text
    assert off.json()["is_totp_enabled"] is False
    await db_session.refresh(admin)
    assert admin.totp_secret_ciphertext is None
    actions = set((await db_session.scalars(select(AdminAuditEntry.action))).all())
    assert {"admin.totp_enabled", "admin.totp_disabled"} <= actions


# --- The Security page ----------------------------------------------------------------------------


async def test_a_password_change_ends_the_other_admin_sessions(
    db_session: AsyncSession, admin: User
) -> None:
    settings = _admin_settings()
    async with (
        _client(db_session, settings, FakeIdentityProvider()) as here,
        _client(db_session, settings, FakeIdentityProvider()) as elsewhere,
    ):
        assert (await _login(here)).status_code == 200
        assert (await _login(elsewhere)).status_code == 200
        assert (await here.post("/auth/dev-login", json={"email": ADMIN})).status_code == 200
        assert await _admin_sessions(db_session, admin) == 2

        too_short = await here.post(
            "/auth/admin/password",
            json={"current_password": PASSWORD, "new_password": "short"},
            headers=_headers(here),
        )
        assert too_short.status_code == 422
        wrong = await here.post(
            "/auth/admin/password",
            json={"current_password": "not the password", "new_password": "x" * 20},
            headers=_headers(here),
        )
        assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "wrong_password"

        changed = await here.post(
            "/auth/admin/password",
            json={"current_password": PASSWORD, "new_password": "a brand new passphrase"},
            headers=_headers(here),
        )
        assert changed.status_code == 200, changed.text

        assert await _admin_sessions(db_session, admin) == 1
        assert (await here.get("/admin/overview")).status_code == 200
        assert (await elsewhere.get("/admin/overview")).status_code == 404
        # The studio session of the same user stays.
        assert (await here.get("/auth/me")).status_code == 200
        # Only the new password signs in now.
        assert (await _login(elsewhere)).status_code == 401
        assert (await _login(elsewhere, password="a brand new passphrase")).status_code == 200


async def test_the_security_page_needs_an_admin_session_and_csrf(
    api: AsyncClient, admin: User
) -> None:
    assert (await api.get("/auth/admin/security")).status_code == 401
    assert (await _login(api)).status_code == 200
    security = (await api.get("/auth/admin/security")).json()
    assert security == {
        "has_password": True,
        "password_set_at": security["password_set_at"],
        "is_totp_enabled": False,
        "totp_enabled_at": None,
        "is_totp_pending": False,
        "is_totp_required": False,
        "can_set_up_totp": True,
    }
    no_csrf = await api.post("/auth/admin/totp/setup", headers=ORIGIN)
    assert no_csrf.status_code == 403


async def test_admin_require_totp_limits_a_session_to_the_security_page(
    db_session: AsyncSession, admin: User
) -> None:
    async with _client(
        db_session, _admin_settings(admin_require_totp=True), FakeIdentityProvider()
    ) as api:
        signed_in = await _login(api)
        assert signed_in.status_code == 200
        assert signed_in.json()["me"]["must_set_up_totp"] is True

        refused = await api.get("/admin/overview")
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "totp_required"
        assert (await api.get("/auth/admin/me")).json()["must_set_up_totp"] is True
        assert (await api.get("/auth/admin/security")).json()["is_totp_required"] is True

        setup = (await api.post("/auth/admin/totp/setup", headers=_headers(api))).json()
        assert (await api.get("/admin/overview")).status_code == 403  # pending is not on
        code = totp.code_at(setup["secret"], time.time())
        await api.post("/auth/admin/totp/enable", json={"code": code}, headers=_headers(api))

        # The same session works once TOTP is on.
        assert (await api.get("/admin/overview")).status_code == 200
        assert (await api.get("/auth/admin/me")).json()["must_set_up_totp"] is False


def test_admin_require_totp_defaults_to_the_environment() -> None:
    assert _settings(admin_require_totp=None).requires_admin_totp is False
    assert _settings(admin_require_totp=None, app_env="production").requires_admin_totp is True
    assert _settings(admin_require_totp=True).requires_admin_totp is True
    assert Settings.model_validate({"admin_require_totp": ""}).admin_require_totp is None


# --- The recovery script --------------------------------------------------------------------------


async def test_the_script_sets_a_password_and_ends_admin_sessions(
    api: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    secret = await _turn_on_totp(api)
    assert secret
    challenge = (await _login(api)).json()["challenge"]
    await api.post(
        "/auth/admin/login/totp",
        json={"challenge": challenge, "code": totp.code_at(secret, time.time() + 30)},
        headers=ORIGIN,
    )
    admin.locked_until = datetime.now(UTC) + timedelta(minutes=5)
    await db_session.flush()

    await set_admin_password.apply(
        db_session, email=" ROOT@example.com ", password="recovered passphrase", reset_totp=True
    )

    await db_session.refresh(admin)
    assert admin.locked_until is None and admin.totp_enabled_at is None
    assert admin.totp_secret_ciphertext is None
    assert await _admin_sessions(db_session, admin) == 0
    assert (await api.get("/admin/overview")).status_code == 404
    signed_in = await _login(api, password="recovered passphrase")
    assert signed_in.json()["totp_required"] is False


@pytest.mark.parametrize(
    ("email", "password", "message"),
    [
        (ALLOWED, "long enough password", "No active admin"),
        ("nobody@example.com", "long enough password", "No active admin"),
        (ADMIN, "short", "at least 12"),
    ],
)
async def test_the_script_refuses(
    db_session: AsyncSession, admin: User, email: str, password: str, message: str
) -> None:
    db_session.add(_user(ALLOWED, role=UserRole.user, password=None))
    await db_session.flush()
    with pytest.raises(set_admin_password.SetPasswordError, match=message):
        await set_admin_password.apply(db_session, email=email, password=password)


def test_the_script_reads_the_password_twice() -> None:
    answers = iter(["first password!", "first password!"])
    assert set_admin_password.read_password(lambda _prompt: next(answers)) == "first password!"
    answers = iter(["first password!", "second password"])
    with pytest.raises(set_admin_password.SetPasswordError, match="differ"):
        set_admin_password.read_password(lambda _prompt: next(answers))
