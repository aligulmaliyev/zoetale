"""M38 E: the landing page's request for access (public, rate-limited, honeypot)."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.waitlist_request import WaitlistRequest
from app.services import admin_service

BODY = {"name": "Leyla", "email": "Leyla@Example.com", "wants": "A series for kids"}


async def _count(db_session: AsyncSession) -> int:
    return int(await db_session.scalar(select(func.count()).select_from(WaitlistRequest)) or 0)


async def test_stored_once_per_waiting_email_and_never_for_a_bot(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await api_client.post("/public/waitlist", json=BODY)
    again = await api_client.post("/public/waitlist", json={**BODY, "email": "leyla@example.com"})
    bot = await api_client.post(
        "/public/waitlist", json={**BODY, "email": "bot@example.com", "website": "http://spam"}
    )

    assert [first.status_code, again.status_code, bot.status_code] == [202, 202, 202]
    assert first.json() == again.json() == bot.json()
    assert await _count(db_session) == 1
    stored = await db_session.scalar(select(WaitlistRequest))
    assert stored is not None and stored.email == "leyla@example.com"


async def test_one_address_is_limited_per_hour(api_client: AsyncClient) -> None:
    statuses = [
        (
            await api_client.post("/public/waitlist", json={**BODY, "email": f"p{n}@example.com"})
        ).status_code
        for n in range(6)
    ]

    assert statuses == [202] * 5 + [429]


async def test_a_bad_email_is_refused(api_client: AsyncClient) -> None:
    response = await api_client.post("/public/waitlist", json={**BODY, "email": "not-an-email"})

    assert response.status_code == 422


async def test_the_source_is_kept_and_shown_to_admins(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await api_client.post(
        "/public/waitlist",
        json={
            **BODY,
            "utm_source": "newsletter",
            "utm_campaign": "beta",
            "referrer": "https://example.org/post",
        },
    )

    assert response.status_code == 202
    [row] = await admin_service.list_waitlist(db_session, None)
    assert row.source == {
        "utm_source": "newsletter",
        "utm_campaign": "beta",
        "referrer": "https://example.org/post",
    }
