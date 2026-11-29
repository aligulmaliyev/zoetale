"""Real signed-in API clients for tests of accounts (sessions, CSRF, keys): development
sign-in on the rolled-back test session, then the 18+ confirmation."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_object_storage, get_storage, get_tts_providers
from app.config import Settings, get_settings
from app.db.models.user import User
from app.db.session import get_session
from app.errors import ProviderPermanentError, ProviderTransientError
from app.main import create_app
from app.providers.factory import server_key
from app.schemas.auth import ApiKeyChangeRead
from app.security.envelope import generate_master_key
from app.services import api_key_service
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from tests.fakes.providers import FakeVoiceDesigner

# A made-up key in Google's shape (so the pattern-based redaction applies too).
PLAIN_KEY = "AIzaSyFakeKeyForTests-0123456789abcdefg"
OTHER_KEY = "AIzaSyOtherFakeKeyForTests-0123456789ab"
MASTER_KEYS = SecretStr(f"k1:{generate_master_key()}")


def account_settings(**changes: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "development",
        "dev_login_enabled": True,
        "allowed_emails": ["ada@example.com", "max@example.com"],
        "initial_admin_email": "owner@example.com",
        "public_base_url": "http://app.test",
        "encryption_master_keys": MASTER_KEYS,
        "encryption_active_key_id": "k1",
        "gemini_api_key": SecretStr(""),
    }
    return get_settings().model_copy(update={**defaults, **changes})


@dataclass
class FakeKeyValidator:
    """Google stand-in for the free key check: accepts every key unless told otherwise,
    and records what it was asked."""

    rejected: set[str] = field(default_factory=set)
    unreachable: bool = False
    checked: list[str] = field(default_factory=list)

    async def validate(self, api_key: SecretStr) -> None:
        key = api_key.get_secret_value()
        self.checked.append(key)
        if self.unreachable:
            raise ProviderTransientError("Gemini network error: stub", {"provider": "gemini"})
        if key in self.rejected:
            raise ProviderPermanentError(
                f"Gemini HTTP 400: API key not valid ({key})",
                {"provider": "gemini", "status_code": 400},
            )


def account_client(
    db_session: AsyncSession,
    settings: Settings,
    *,
    validator: FakeKeyValidator | None = None,
    designer: FakeVoiceDesigner | None = None,
    storage: LocalStorage | None = None,
    tts_providers: TtsProviders | None = None,
) -> AsyncClient:
    app = create_app(settings)
    app.state.key_validator = validator or FakeKeyValidator()
    # Looking up designed voices with a new key never reaches Google.
    voice_designer = designer or FakeVoiceDesigner()
    app.state.voice_designer_factory = lambda _key: voice_designer

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override

    app.dependency_overrides[get_object_storage] = lambda: None
    if storage is not None:
        app.dependency_overrides[get_storage] = lambda: storage
    if tts_providers is not None:
        app.dependency_overrides[get_tts_providers] = lambda: tts_providers
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1")
    # M42: keys are no longer saved over HTTP; `save_key` seeds one through the service.
    _CLIENT_CONTEXT[id(client)] = _ClientContext(
        app=app, session=db_session, settings=settings, tts_providers=tts_providers
    )
    return client


@dataclass
class _ClientContext:
    app: FastAPI
    session: AsyncSession
    settings: Settings
    tts_providers: TtsProviders | None


_CLIENT_CONTEXT: dict[int, _ClientContext] = {}


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["csrf"]}


async def sign_in(client: AsyncClient, email: str = "ada@example.com") -> dict[str, object]:
    """Development sign-in and the 18+ confirmation; returns `/auth/me`."""
    response = await client.post("/auth/dev-login", json={"email": email})
    assert response.status_code == 200, response.text
    confirmed = await client.post("/auth/confirm-age", headers=csrf(client))
    assert confirmed.status_code == 200, confirmed.text
    me: dict[str, object] = confirmed.json()
    return me


async def accept_terms(client: AsyncClient) -> None:
    terms = (await client.get("/account/gemini-terms")).json()
    response = await client.post(
        "/account/gemini-terms/acknowledge",
        json={"version": terms["version"]},
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text


async def save_key(client: AsyncClient, key: str = PLAIN_KEY) -> dict[str, object]:
    """A user's own key as M22 saved it (M42: `PUT /account/api-key` is 410; keys saved
    before still exist and can be removed or retired). Returns what the route answered."""
    context = _CLIENT_CONTEXT[id(client)]
    me = (await client.get("/auth/me")).json()
    user = await context.session.get(User, uuid.UUID(str(me["id"])))
    assert user is not None
    tts_providers = context.tts_providers or TtsProviders.from_settings(
        context.settings, server_key(context.settings)
    )
    change = await api_key_service.save_key(
        context.session,
        user,
        key,
        validator=context.app.state.key_validator,
        master_keys=context.settings.master_keys(),
        designer_for=context.app.state.voice_designer_factory,
        tts_providers=tts_providers,
    )
    body: dict[str, object] = ApiKeyChangeRead.from_change(change, can_store_keys=True).model_dump(
        mode="json"
    )
    return body


def restore_pre_m47_baseline(database_url: str) -> None:
    """M47: migration 0060 opens sign-up (`open_signups`) and gives the Free plan no
    one-time credits. Tests start from the baseline the earlier tests were written for: the
    closed beta (the allowlist, grants, and invites decide) and 250 credits at sign-up. The
    M47 tests switch to the production values in their own transaction, and
    `test_open_signup_migration.py` checks what 0060 itself sets."""

    async def close() -> None:
        engine = create_async_engine(database_url, poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE feature_flags SET is_enabled = false WHERE key = 'open_signups'")
            )
            await connection.execute(
                text(
                    "UPDATE plan_entitlements SET value = '250' WHERE key = 'one_time_credits' "
                    "AND plan_id = (SELECT id FROM plans WHERE code = 'free')"
                )
            )
        await engine.dispose()

    asyncio.run(close())
