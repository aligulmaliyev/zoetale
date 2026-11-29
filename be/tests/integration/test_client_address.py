"""M48 B3: behind Traefik the client address comes from `X-Forwarded-For`, trusted only from
the proxy's network (uvicorn `--proxy-headers` with `FORWARDED_ALLOW_IPS`). The sign-up limit
per network (M47) then counts the real client, and a client that sends its own header from
outside that network is counted by its socket address."""

from collections.abc import AsyncIterator

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.deps import get_object_storage
from app.db.enums import FeatureKey
from app.db.models.platform import FeatureFlag
from app.db.models.user import User
from app.db.session import get_session
from app.main import create_app
from app.services.waitlist_service import hash_address
from tests.accounts import account_settings

# The `web` network's subnet on the server, as `FORWARDED_ALLOW_IPS` names it.
PROXY_SUBNET = "172.18.0.0/16"
TRAEFIK = "172.18.0.2"
SECRET = "a-session-secret-of-at-least-32-characters"  # noqa: S105 (a test value)


def _client(db_session: AsyncSession, peer: str) -> AsyncClient:
    app = create_app(account_settings(session_secret=SecretStr(SECRET)))

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_object_storage] = lambda: None
    # uvicorn's and httpx's ASGI types differ only in their annotations.
    behind_proxy = ProxyHeadersMiddleware(app, trusted_hosts=PROXY_SUBNET)  # type: ignore[arg-type]
    transport = ASGITransport(app=behind_proxy, client=(peer, 40000))  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test/api/v1")


async def _sign_up(
    client: AsyncClient, db_session: AsyncSession, email: str, forwarded_for: str
) -> str | None:
    response = await client.post(
        "/auth/dev-login", json={"email": email}, headers={"X-Forwarded-For": forwarded_for}
    )
    assert response.status_code == 200, response.text
    return await db_session.scalar(select(User.signup_ip_hash).where(User.email == email))


def _expected(address: str) -> str:
    return hash_address(f"sign-up:{address}", SECRET)


async def _open_sign_up(db_session: AsyncSession) -> None:
    await db_session.execute(
        update(FeatureFlag)
        .where(FeatureFlag.key == FeatureKey.open_signups)
        .values(is_enabled=True)
    )


async def test_the_proxy_s_forwarded_address_is_the_client(db_session: AsyncSession) -> None:
    await _open_sign_up(db_session)
    async with _client(db_session, TRAEFIK) as client:
        counted = await _sign_up(client, db_session, "one@example.com", "203.0.113.7")
    assert counted == _expected("203.0.113.7")


async def test_a_header_from_outside_the_proxy_network_is_ignored(
    db_session: AsyncSession,
) -> None:
    await _open_sign_up(db_session)
    async with _client(db_session, "198.51.100.9") as client:
        counted = await _sign_up(client, db_session, "two@example.com", "203.0.113.7")
    assert counted == _expected("198.51.100.9")


async def test_only_the_address_the_proxy_appended_counts(db_session: AsyncSession) -> None:
    """A client's own `X-Forwarded-For` ends up before the one Traefik appends: the address
    counted is the last one outside the trusted network, so a client cannot pick another."""
    await _open_sign_up(db_session)
    async with _client(db_session, TRAEFIK) as client:
        counted = await _sign_up(client, db_session, "three@example.com", "10.9.9.9, 203.0.113.8")
    assert counted == _expected("203.0.113.8")
