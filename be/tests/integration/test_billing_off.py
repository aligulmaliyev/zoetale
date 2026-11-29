"""M48 B2: `BILLING_PROVIDER=off` until Paddle is ready. Nothing can be bought (checkout,
subscription changes, the portal, and webhooks answer `503 billing_unavailable`); the
catalog says so; the balance, gifts, and credits keep working."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import GiftKind
from app.db.models.credit_gift import CreditGift
from tests.accounts import account_client, account_settings, csrf, sign_in


@pytest.fixture
async def api(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with account_client(db_session, account_settings(billing_provider="off")) as client:
        await sign_in(client)
        yield client


def _is_unavailable(response: Response) -> bool:
    return (
        response.status_code == 503
        and response.json()["error"]["code"] == "billing_unavailable"
        and "Retry-After" not in response.headers
    )


async def test_billing_off_refuses_checkout(api: AsyncClient) -> None:
    catalog: dict[str, Any] = (await api.get("/billing/catalog")).json()
    pack_id = catalog["packs"][0]["id"] if catalog["packs"] else None
    started = await api.post(
        "/billing/checkout", json={"credit_pack_id": pack_id}, headers=csrf(api)
    )
    assert _is_unavailable(started), started.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/billing/portal"),
        ("POST", "/billing/subscription/cancel"),
        ("POST", "/billing/subscription/resume"),
        ("POST", "/billing/webhooks/paddle"),
        ("POST", "/billing/webhooks/fake"),
    ],
)
async def test_billing_off_refuses_everything_that_sells(
    api: AsyncClient, method: str, path: str
) -> None:
    response = await api.request(method, path, headers=csrf(api), content=b"{}")
    assert _is_unavailable(response), response.text


async def test_the_catalog_says_nothing_is_sold(api: AsyncClient) -> None:
    for path in ("/billing/catalog", "/public/catalog"):
        catalog: dict[str, Any] = (await api.get(path)).json()
        assert catalog["provider"] == "off"
        prices = [price for plan in catalog["plans"] for price in plan["prices"]]
        assert all(not item["is_available"] for item in [*prices, *catalog["packs"]])


async def test_the_balance_and_a_gift_still_work(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    before: dict[str, Any] = (await api.get("/billing/me")).json()
    assert before["has_portal"] is False
    gift = CreditGift(
        name={"en": "Friends", "az": "Dostlar"},
        credits=25,
        kind=GiftKind.code,
        code="FRIENDS-25",
        is_active=True,
        claims_count=0,
        note="",
    )
    db_session.add(gift)
    await db_session.flush()

    redeemed = await api.post("/gifts/redeem", json={"code": "FRIENDS-25"}, headers=csrf(api))

    assert redeemed.status_code == 200, redeemed.text
    after: dict[str, Any] = (await api.get("/billing/me")).json()
    assert after["credits"]["lasting"] == before["credits"]["lasting"] + 25
