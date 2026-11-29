"""Accounts, step 1 (M21): sign-in with Google (a fake identity provider; no call reaches
Google) and the development sign-in, server-side sessions with their limits, the CSRF
check, signing out (here and everywhere), the 18+ confirmation, and the production
start-up guard."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.responses import RedirectResponse
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import Response

from app.api.deps import get_object_storage
from app.config import Settings, get_settings
from app.db.base import FIRST_ADMIN_ID
from app.db.enums import UserStatus
from app.db.models.user import User, UserSession
from app.db.session import get_session
from app.errors import ConfigurationError, ProviderPermanentError
from app.main import check_settings, create_app
from app.providers.base import Identity
from app.security.envelope import generate_master_key
from tests.factories import make_series

ALLOWED = "ada@example.com"
_MASTER_KEYS: dict[str, object] = {
    "encryption_master_keys": SecretStr(f"k1:{generate_master_key()}"),
    "encryption_active_key_id": "k1",
    "gemini_api_key": SecretStr(""),
}


@dataclass
class FakeIdentityProvider:
    """Google stand-in: the next callback proves `identity` (or fails)."""

    identity: Identity | None = None
    redirects: list[str] = field(default_factory=list)

    async def authorization_redirect(self, request: Request, redirect_uri: str) -> Response:
        self.redirects.append(redirect_uri)
        return RedirectResponse("https://accounts.example/authorize", status_code=302)

    async def identity_from_callback(self, request: Request) -> Identity:
        if self.identity is None:
            raise ProviderPermanentError("Google sign-in failed.", {"provider": "google"})
        return self.identity


def _settings(**changes: object) -> Settings:
    defaults: dict[str, object] = {
        "initial_admin_email": "owner@example.com",
        "app_env": "development",
        "dev_login_enabled": True,
        "allowed_emails": [ALLOWED, "max@example.com"],
        "public_base_url": "http://app.test",
    }
    return get_settings().model_copy(update={**defaults, **changes})


@pytest.fixture
def identity_provider() -> FakeIdentityProvider:
    return FakeIdentityProvider()


def _client(
    db_session: AsyncSession, settings: Settings, provider: FakeIdentityProvider
) -> AsyncClient:
    app = create_app(settings)
    app.state.identity_provider = provider

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override

    app.dependency_overrides[get_object_storage] = lambda: None
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1")


@pytest.fixture
async def api(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> AsyncIterator[AsyncClient]:
    async with _client(db_session, _settings(), identity_provider) as client:
        yield client


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["csrf"]}


async def _dev_login(client: AsyncClient, email: str = ALLOWED) -> dict[str, object]:
    response = await client.post("/auth/dev-login", json={"email": email})
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


# --- Development sign-in, sessions, CSRF -------------------------------------------------------


async def test_dev_login_signs_in_an_allowlisted_email(api: AsyncClient) -> None:
    me = await _dev_login(api, "  Ada@Example.com ")

    assert me["email"] == ALLOWED and me["is_age_confirmed"] is False
    assert me["role"] == "user"
    set_cookie = api.cookies
    assert set_cookie.get("session") and set_cookie.get("csrf")
    again = await api.get("/auth/me")
    assert again.status_code == 200 and again.json()["id"] == me["id"]


async def test_the_session_cookie_is_http_only(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> None:
    async with _client(db_session, _settings(), identity_provider) as client:
        response = await client.post("/auth/dev-login", json={"email": ALLOWED})
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(item for item in cookies if item.startswith("session="))
    csrf_cookie = next(item for item in cookies if item.startswith("csrf="))
    assert "HttpOnly" in session_cookie and "samesite=lax" in session_cookie.lower()
    assert "HttpOnly" not in csrf_cookie and "samesite=strict" in csrf_cookie.lower()


async def test_only_allowlisted_emails_sign_in(api: AsyncClient) -> None:
    response = await api.post("/auth/dev-login", json={"email": "eve@example.com"})

    assert response.status_code == 403
    assert response.json()["error"]["details"]["reason"] == "not_allowed"
    assert (await api.get("/auth/me")).status_code == 401


async def test_an_empty_allowlist_lets_nobody_in(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> None:
    settings = _settings(allowed_emails=[], allow_all_emails=False)
    async with _client(db_session, settings, identity_provider) as client:
        refused = await client.post("/auth/dev-login", json={"email": ALLOWED})
        admin = await client.post("/auth/dev-login", json={"email": "owner@example.com"})

    assert refused.status_code == 403
    assert refused.json()["error"]["details"]["reason"] == "not_allowed"
    assert admin.status_code == 200


def test_an_empty_allowlist_setting_is_an_empty_list() -> None:
    settings = Settings(allowed_emails=" , ")  # type: ignore[arg-type]

    assert settings.allowed_emails == [] and settings.allow_all_emails is False


async def test_allow_all_emails_lets_every_verified_email_in(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> None:
    settings = _settings(allowed_emails=[], allow_all_emails=True)
    async with _client(db_session, settings, identity_provider) as client:
        response = await client.post("/auth/dev-login", json={"email": "eve@example.com"})

    assert response.status_code == 200 and response.json()["email"] == "eve@example.com"


async def test_dev_login_is_unavailable_unless_enabled(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> None:
    async with _client(db_session, _settings(dev_login_enabled=False), identity_provider) as api:
        response = await api.post("/auth/dev-login", json={"email": ALLOWED})
        config = (await api.get("/auth/config")).json()

    assert response.status_code == 404
    assert config == {
        "is_google_enabled": True,
        "is_dev_login_enabled": False,
        "is_apple_sign_in_shown": True,
        "is_email_sign_in_shown": True,
        "is_signup_open": False,
    }


async def test_a_state_change_needs_the_session_csrf_token(api: AsyncClient) -> None:
    await _dev_login(api)

    missing = await api.post("/auth/confirm-age")
    wrong = await api.post("/auth/confirm-age", headers={"X-CSRF-Token": "nope"})
    foreign = await api.post(
        "/auth/confirm-age", headers={**_csrf(api), "Origin": "https://evil.example"}
    )
    confirmed = await api.post("/auth/confirm-age", headers=_csrf(api))

    assert missing.status_code == wrong.status_code == foreign.status_code == 403
    assert confirmed.status_code == 200 and confirmed.json()["is_age_confirmed"] is True
    again = await api.post("/auth/confirm-age", headers=_csrf(api))
    assert again.json()["is_age_confirmed"] is True


async def test_sign_out_ends_this_session(api: AsyncClient) -> None:
    await _dev_login(api)

    assert (await api.post("/auth/logout", headers=_csrf(api))).status_code == 204

    assert (await api.get("/auth/me")).status_code == 401


async def test_sign_out_everywhere_ends_every_session_of_the_user(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> None:
    async with (
        _client(db_session, _settings(), identity_provider) as laptop,
        _client(db_session, _settings(), identity_provider) as phone,
        _client(db_session, _settings(), identity_provider) as other_user,
    ):
        await _dev_login(laptop)
        await _dev_login(phone)
        await _dev_login(other_user, "max@example.com")

        assert (await laptop.post("/auth/logout-all", headers=_csrf(laptop))).status_code == 204

        assert (await laptop.get("/auth/me")).status_code == 401
        assert (await phone.get("/auth/me")).status_code == 401
        assert (await other_user.get("/auth/me")).status_code == 200


@pytest.mark.parametrize(
    ("created_days_ago", "last_seen_days_ago", "is_alive"),
    [(1, 0, True), (29, 6, True), (31, 0, False), (10, 8, False)],
)
async def test_sessions_expire_and_end_when_idle(
    api: AsyncClient,
    db_session: AsyncSession,
    created_days_ago: int,
    last_seen_days_ago: int,
    is_alive: bool,
) -> None:
    await _dev_login(api)
    user_session = await db_session.scalar(select(UserSession))
    assert user_session is not None
    now = datetime.now(UTC)
    user_session.expires_at = now - timedelta(days=created_days_ago) + timedelta(days=30)
    user_session.last_seen_at = now - timedelta(days=last_seen_days_ago)
    await db_session.flush()

    response = await api.get("/auth/me")

    assert (response.status_code == 200) is is_alive
    remaining = await db_session.scalar(select(UserSession))
    assert (remaining is not None) is is_alive


async def test_a_disabled_user_is_signed_out(api: AsyncClient, db_session: AsyncSession) -> None:
    await _dev_login(api)
    user = await db_session.scalar(select(User).where(User.email == ALLOWED))
    assert user is not None
    user.status = UserStatus.disabled
    await db_session.flush()

    assert (await api.get("/auth/me")).status_code == 401
    refused = await api.post("/auth/dev-login", json={"email": ALLOWED})
    assert refused.status_code == 403 and refused.json()["error"]["details"]["reason"] == "disabled"


# --- Google ----------------------------------------------------------------------------


def _google(email: str = ALLOWED, *, verified: bool = True, subject: str = "g-1") -> Identity:
    return Identity(
        subject=subject,
        email=email,
        is_email_verified=verified,
        name="Ada Lovelace",
        picture_url="https://example.com/ada.png",
    )


async def test_google_sign_in_starts_at_google_and_returns_signed_in(
    api: AsyncClient, identity_provider: FakeIdentityProvider
) -> None:
    started = await api.get("/auth/google/login")
    assert started.status_code == 302
    assert identity_provider.redirects == ["http://app.test/api/v1/auth/google/callback"]

    identity_provider.identity = _google()
    back = await api.get("/auth/google/callback?code=c&state=s")

    assert back.status_code == 303 and back.headers["location"] == "http://app.test/app"
    me = (await api.get("/auth/me")).json()
    assert (me["email"], me["display_name"], me["avatar_url"]) == (
        ALLOWED,
        "Ada Lovelace",
        "https://example.com/ada.png",
    )


async def test_google_sign_in_returns_to_the_page_it_started_from(
    api: AsyncClient, identity_provider: FakeIdentityProvider
) -> None:
    """M46: `next` rides along from the login to the callback; only a path on this site."""
    started = await api.get("/auth/google/login", params={"next": "/app/series/s-1/episodes?x=1"})
    assert started.status_code == 302
    identity_provider.identity = _google()
    back = await api.get("/auth/google/callback?code=c&state=s")
    assert back.headers["location"] == "http://app.test/app/series/s-1/episodes?x=1"


async def test_google_sign_in_ignores_a_next_off_the_site(
    api: AsyncClient, identity_provider: FakeIdentityProvider
) -> None:
    for unsafe in ("//evil.example/app", "https://evil.example", "/\\evil.example", "app"):
        await api.get("/auth/google/login", params={"next": unsafe})
        identity_provider.identity = _google()
        back = await api.get("/auth/google/callback?code=c&state=s")
        assert back.headers["location"] == "http://app.test/app", unsafe


async def test_google_sign_in_remembers_the_last_method_for_the_sign_in_card(
    api: AsyncClient, identity_provider: FakeIdentityProvider
) -> None:
    """M40: "Last used": a readable cookie with the method and email; sign-out keeps it,
    sign-out of all devices clears it."""
    identity_provider.identity = _google()
    back = await api.get("/auth/google/callback?code=c&state=s")

    cookie = next(
        header
        for header in back.headers.get_list("set-cookie")
        if header.startswith("last_sign_in=")
    )
    assert cookie.startswith("last_sign_in=google%3Aada%40example.com;")
    assert "httponly" not in cookie.lower() and "samesite=lax" in cookie.lower()
    assert "max-age=31536000" in cookie.lower()

    signed_out = await api.post("/auth/logout", headers=_csrf(api))
    assert signed_out.status_code == 204
    assert not any(
        header.startswith("last_sign_in=") for header in signed_out.headers.get_list("set-cookie")
    )
    assert api.cookies.get("last_sign_in") == "google%3Aada%40example.com"

    await api.get("/auth/google/callback?code=c&state=s")
    everywhere = await api.post("/auth/logout-all", headers=_csrf(api))
    assert everywhere.status_code == 204
    assert api.cookies.get("last_sign_in") is None


@pytest.mark.parametrize(
    ("identity", "error"),
    [
        (None, "google_failed"),
        (_google(verified=False), "unverified"),
        (_google("eve@example.com"), "not_allowed"),
    ],
)
async def test_google_sign_in_failures_go_back_to_the_sign_in_page(
    api: AsyncClient,
    identity_provider: FakeIdentityProvider,
    identity: Identity | None,
    error: str,
) -> None:
    identity_provider.identity = identity

    back = await api.get("/auth/google/callback?code=c&state=s")

    location = urlparse(back.headers["location"])
    assert (location.path, parse_qs(location.query)) == ("/sign-in", {"error": [error]})
    assert (await api.get("/auth/me")).status_code == 401


async def test_a_user_keeps_their_google_account(
    api: AsyncClient, identity_provider: FakeIdentityProvider, db_session: AsyncSession
) -> None:
    db_session.add(User(email=ALLOWED, acknowledgements=[]))
    await db_session.flush()
    identity_provider.identity = _google(subject="g-first")
    await api.get("/auth/google/callback?code=c&state=s")
    user = await db_session.scalar(select(User).where(User.email == ALLOWED))
    assert user is not None and user.google_sub == "g-first"  # claimed at the first sign-in

    identity_provider.identity = _google(subject="g-other")
    api.cookies.clear()
    back = await api.get("/auth/google/callback?code=c&state=s")

    assert "error=other_account" in back.headers["location"]


async def test_the_first_sign_in_of_the_initial_admin_claims_the_existing_data(
    api: AsyncClient,
    identity_provider: FakeIdentityProvider,
    db_session: AsyncSession,
) -> None:
    series = make_series()
    db_session.add(series)
    await db_session.flush()
    assert series.owner_id == FIRST_ADMIN_ID  # made before accounts: the first admin's

    # Not on the allowlist, but the initial admin always may sign in.
    identity_provider.identity = _google("Owner@Example.com", subject="g-owner")
    back = await api.get("/auth/google/callback?code=c&state=s")

    assert back.headers["location"] == "http://app.test/app"
    me = (await api.get("/auth/me")).json()
    assert (me["id"], me["email"], me["role"]) == (
        str(FIRST_ADMIN_ID),
        "owner@example.com",
        "admin",
    )
    admin = await db_session.get(User, FIRST_ADMIN_ID)
    assert admin is not None and admin.google_sub == "g-owner"


async def test_the_first_admin_is_claimed_once(
    api: AsyncClient, identity_provider: FakeIdentityProvider, db_session: AsyncSession
) -> None:
    admin = await db_session.get(User, FIRST_ADMIN_ID)
    assert admin is not None
    admin.email, admin.google_sub = "someone@example.com", "g-someone"
    await db_session.flush()

    identity_provider.identity = _google("owner@example.com", subject="g-owner")
    await api.get("/auth/google/callback?code=c&state=s")

    me = (await api.get("/auth/me")).json()
    assert me["id"] != str(FIRST_ADMIN_ID) and me["role"] == "user"


async def test_google_sign_in_without_configuration_says_so(
    db_session: AsyncSession,
) -> None:
    settings = _settings(google_oauth_client_id="", google_oauth_client_secret=SecretStr(""))
    app = create_app(settings)

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1") as api:
        started = await api.get("/auth/google/login")
        config = (await api.get("/auth/config")).json()

    assert "error=unavailable" in started.headers["location"]
    assert config["is_google_enabled"] is False


# --- The production guard --------------------------------------------------------------

_PRODUCTION_BILLING: dict[str, object] = {
    "gemini_api_key": SecretStr("AIza" + "p" * 35),
    "billing_provider": "paddle",
    "paddle_api_key": SecretStr("pdl_test_key"),
    "paddle_webhook_secret": SecretStr("pdl_ntfset_secret"),
    "paddle_client_token": "test_client_token",
}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"dev_login_enabled": True}, "DEV_LOGIN_ENABLED"),
        ({"allow_all_emails": True}, "ALLOW_ALL_EMAILS"),
        # M42: the platform pays, so production needs its key and a real payment provider.
        ({"gemini_api_key": SecretStr("")}, "GEMINI_API_KEY"),
        ({"billing_provider": "fake"}, "BILLING_PROVIDER=fake"),
        ({"paddle_webhook_secret": SecretStr("")}, "PADDLE_API_KEY"),
        ({"encryption_master_keys": SecretStr("")}, "ENCRYPTION_MASTER_KEYS"),
        ({"session_secret": SecretStr("")}, "SESSION_SECRET"),
        ({"public_base_url": "http://studio.example"}, "https"),
        ({"admin_public_base_url": "http://admin.studio.example"}, "ADMIN_PUBLIC_BASE_URL"),
        ({"admin_require_totp": False}, "ADMIN_REQUIRE_TOTP"),
    ],
)
def test_production_refuses_unsafe_settings(changes: dict[str, object], message: str) -> None:
    safe = {
        "app_env": "production",
        "dev_login_enabled": False,
        "allow_all_emails": False,
        "session_secret": SecretStr("s" * 48),
        "public_base_url": "https://studio.example",
        "admin_public_base_url": "https://admin.studio.example",
        **_MASTER_KEYS,
        **_PRODUCTION_BILLING,
    }
    settings = get_settings().model_copy(update={**safe, **changes})

    with pytest.raises(ConfigurationError, match=message):
        check_settings(settings)
    with pytest.raises(ConfigurationError, match=message):
        create_app(settings)


def test_production_starts_with_safe_settings() -> None:
    settings = get_settings().model_copy(
        update={
            "app_env": "production",
            "dev_login_enabled": False,
            "allow_all_emails": False,
            "session_secret": SecretStr("s" * 48),
            "public_base_url": "https://studio.example",
            "admin_public_base_url": "https://admin.studio.example",
            **_MASTER_KEYS,
            **_PRODUCTION_BILLING,
        }
    )
    check_settings(settings)
    assert create_app(settings) is not None


def test_production_starts_with_billing_off_and_no_paddle_keys() -> None:
    """M48: `BILLING_PROVIDER=off` until Paddle is ready (`fake` is still refused above)."""
    settings = get_settings().model_copy(
        update={
            "app_env": "production",
            "dev_login_enabled": False,
            "allow_all_emails": False,
            "session_secret": SecretStr("s" * 48),
            "public_base_url": "https://studio.example",
            "admin_public_base_url": "https://admin.studio.example",
            **_MASTER_KEYS,
            **_PRODUCTION_BILLING,
            "billing_provider": "off",
            "paddle_api_key": SecretStr(""),
            "paddle_webhook_secret": SecretStr(""),
            "paddle_client_token": "",
        }
    )
    check_settings(settings)
    assert create_app(settings).state.billing_provider is None


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_unreadable_master_keys_stop_the_server_in_any_environment(app_env: str) -> None:
    settings = _settings(
        app_env=app_env,
        dev_login_enabled=False,
        session_secret=SecretStr("s" * 48),
        public_base_url="https://studio.example",
        encryption_master_keys=SecretStr("k1:not-a-key"),
        encryption_active_key_id="k1",
    )

    with pytest.raises(ConfigurationError, match="Master key 'k1'"):
        check_settings(settings)
