"""M47: open sign-up and credit gifts (`plans/milestones/M47/M47-decisions.md`).

The test baseline is the closed beta with 250 credits at sign-up (`conftest`); each test
here switches to what migration 0060 sets in its own rolled-back transaction: sign-up open
and no credits at sign-up.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    CreditBucket,
    CreditEntryKind,
    EntitlementKey,
    FeatureKey,
    GiftKind,
    UserRole,
)
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.billing import CreditEntry, Plan, PlanEntitlement
from app.db.models.credit_gift import CreditGift, CreditGiftClaim
from app.db.models.platform import FeatureFlag
from app.db.models.user import User
from app.errors import GiftUnavailableError
from app.services import gifts
from tests.accounts import account_client, account_settings, csrf, sign_in
from tests.integration.test_auth import FakeIdentityProvider, _google

ADMIN = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"
STRANGER = "stranger@example.com"


async def _open_sign_up(db_session: AsyncSession, *, is_open: bool = True) -> None:
    """What migration 0060 sets: sign-up open, no credits at sign-up."""
    await db_session.execute(
        update(FeatureFlag)
        .where(FeatureFlag.key == FeatureKey.open_signups)
        .values(is_enabled=is_open)
    )
    await _free_credits(db_session, 0)


async def _free_credits(db_session: AsyncSession, credits: int) -> None:
    free_id = select(Plan.id).where(Plan.code == "free").scalar_subquery()
    await db_session.execute(
        update(PlanEntitlement)
        .where(
            PlanEntitlement.plan_id == free_id,
            PlanEntitlement.key == EntitlementKey.one_time_credits,
        )
        .values(value=credits)
    )


async def _gift(
    db_session: AsyncSession,
    *,
    kind: GiftKind = GiftKind.first_n,
    credits: int = 250,
    max_claims: int | None = 50,
    code: str | None = None,
    is_active: bool = True,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
) -> CreditGift:
    gift = CreditGift(
        name={"en": "Launch gift", "az": "Start hədiyyəsi"},
        credits=credits,
        kind=kind,
        max_claims=max_claims,
        code=code,
        is_active=is_active,
        starts_at=starts_at,
        ends_at=ends_at,
        claims_count=0,
        note="",
    )
    db_session.add(gift)
    await db_session.flush()
    return gift


def _settings(**changes: object) -> Any:
    return account_settings(admin_public_base_url=ADMIN_ORIGIN, **changes)


@pytest.fixture
async def stranger(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """A signed-in user who is on no list: let in by open sign-up."""
    await _open_sign_up(db_session)
    async with account_client(db_session, _settings()) as client:
        await sign_in(client, STRANGER)
        yield client


async def _me(client: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (await client.get("/billing/me")).json()
    return body


def _reason(response: Any) -> str:
    return str(response.json()["error"]["details"]["reason"])


# --- Open sign-up ----------------------------------------------------------------------------


async def test_open_sign_up_lets_a_stranger_in_with_no_credits(stranger: AsyncClient) -> None:
    me = await _me(stranger)
    assert (me["plan_code"], me["credits"]["available"], me["credits"]["lasting"]) == (
        "free",
        0,
        0,
    )
    history = (await stranger.get("/billing/credits")).json()["items"]
    assert history == []


async def test_raising_the_free_credits_again_gives_them_at_sign_up(
    db_session: AsyncSession,
) -> None:
    await _open_sign_up(db_session)
    await _free_credits(db_session, 40)
    async with account_client(db_session, _settings()) as client:
        await sign_in(client, STRANGER)
        assert (await _me(client))["credits"]["lasting"] == 40


async def test_closed_sign_up_refuses_a_stranger(db_session: AsyncSession) -> None:
    await _open_sign_up(db_session, is_open=False)
    async with account_client(db_session, _settings()) as client:
        refused = await client.post("/auth/dev-login", json={"email": STRANGER})
        config = (await client.get("/auth/config")).json()
    assert refused.status_code == 403 and _reason(refused) == "not_allowed"
    assert config["is_signup_open"] is False


async def test_the_auth_config_says_when_sign_up_is_open(db_session: AsyncSession) -> None:
    await _open_sign_up(db_session)
    async with account_client(db_session, _settings()) as client:
        assert (await client.get("/auth/config")).json()["is_signup_open"] is True


async def test_sign_ups_are_limited_per_network(db_session: AsyncSession) -> None:
    await _open_sign_up(db_session)
    async with account_client(db_session, _settings(signup_max_per_hour=2)) as client:
        for email in ("one@example.com", "two@example.com"):
            assert (await client.post("/auth/dev-login", json={"email": email})).status_code == 200
        third = await client.post("/auth/dev-login", json={"email": "three@example.com"})
        # An existing account is never counted.
        again = await client.post("/auth/dev-login", json={"email": "one@example.com"})

    assert third.status_code == 429 and third.json()["error"]["code"] == "rate_limited"
    assert int(third.headers["Retry-After"]) > 0
    assert again.status_code == 200
    created = await db_session.scalar(
        select(func.count()).select_from(User).where(User.email == "three@example.com")
    )
    assert created == 0


async def test_a_limited_google_sign_up_goes_back_to_the_card(db_session: AsyncSession) -> None:
    await _open_sign_up(db_session)
    provider = FakeIdentityProvider()
    async with account_client(db_session, _settings(signup_max_per_hour=1)) as client:
        client._transport.app.state.identity_provider = provider  # type: ignore[attr-defined]
        provider.identity = _google("first@example.com", subject="g-first")
        first = await client.get("/auth/google/callback?code=c&state=s")
        provider.identity = _google("second@example.com", subject="g-second")
        second = await client.get("/auth/google/callback?code=c&state=s")

    assert first.status_code == 303 and first.headers["location"] == "http://app.test/app"
    assert second.headers["location"] == "http://app.test/sign-in?error=rate_limited"


# --- Gifts in the studio --------------------------------------------------------------------


async def test_a_gift_is_offered_then_claimed_once(
    stranger: AsyncClient, db_session: AsyncSession
) -> None:
    gift = await _gift(db_session, max_claims=50)
    offered = (await stranger.get("/gifts/available")).json()["gift"]
    assert offered == {
        "id": str(gift.id),
        "name": {"en": "Launch gift", "az": "Start hədiyyəsi"},
        "credits": 250,
        "max_claims": 50,
        "remaining": 50,
    }
    public = (await stranger.get("/public/gift")).json()["gift"]
    assert public == offered

    claimed = await stranger.post(
        "/gifts/claim", json={"gift_id": str(gift.id)}, headers=csrf(stranger)
    )
    again = await stranger.post(
        "/gifts/claim", json={"gift_id": str(gift.id)}, headers=csrf(stranger)
    )

    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["credits"] == 250 and claimed.json()["gift"]["remaining"] == 49
    assert again.status_code == 409 and _reason(again) == "gift_already_claimed"
    assert (await stranger.get("/gifts/available")).json()["gift"] is None
    assert (await stranger.get("/public/gift")).json()["gift"]["remaining"] == 49
    me = await _me(stranger)
    assert (me["credits"]["lasting"], me["credits"]["available"]) == (250, 250)
    entry = await db_session.scalar(
        select(CreditEntry).where(CreditEntry.kind == CreditEntryKind.gift)
    )
    assert entry is not None
    assert (entry.bucket, entry.delta, entry.note) == (CreditBucket.lasting, 250, "Launch gift")
    audited = await db_session.scalar(
        select(AdminAuditEntry).where(AdminAuditEntry.action == "gift.claimed")
    )
    assert audited is not None and audited.target_id == str(gift.id)


async def test_a_paused_expired_or_full_gift_is_not_offered_or_claimed(
    stranger: AsyncClient, db_session: AsyncSession
) -> None:
    now = datetime.now(UTC)
    paused = await _gift(db_session, is_active=False)
    ended = await _gift(db_session, ends_at=now - timedelta(minutes=1))
    later = await _gift(db_session, starts_at=now + timedelta(days=1))
    full = await _gift(db_session, max_claims=1)
    full.claims_count = 1
    await db_session.flush()

    assert (await stranger.get("/gifts/available")).json()["gift"] is None
    assert (await stranger.get("/public/gift")).json()["gift"] is None
    reasons = []
    for gift in (paused, ended, later, full):
        response = await stranger.post(
            "/gifts/claim", json={"gift_id": str(gift.id)}, headers=csrf(stranger)
        )
        assert response.status_code == 409
        reasons.append(_reason(response))
    assert reasons == ["gift_paused", "gift_expired", "gift_expired", "gift_all_taken"]
    assert (await _me(stranger))["credits"]["available"] == 0


async def test_a_code_gift_is_redeemed_within_its_limit_and_window(
    db_session: AsyncSession, stranger: AsyncClient
) -> None:
    await _gift(db_session, kind=GiftKind.code, code="FRIENDS-25", credits=25, max_claims=2)
    await _gift(
        db_session,
        kind=GiftKind.code,
        code="OLD",
        max_claims=None,
        ends_at=datetime.now(UTC) - timedelta(days=1),
    )
    # A code gift is never offered by itself.
    assert (await stranger.get("/gifts/available")).json()["gift"] is None

    unknown = await stranger.post("/gifts/redeem", json={"code": "nope"}, headers=csrf(stranger))
    old = await stranger.post("/gifts/redeem", json={"code": "old"}, headers=csrf(stranger))
    redeemed = await stranger.post(
        "/gifts/redeem", json={"code": " friends-25 "}, headers=csrf(stranger)
    )
    twice = await stranger.post(
        "/gifts/redeem", json={"code": "FRIENDS-25"}, headers=csrf(stranger)
    )
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "gift_invalid"
    assert old.status_code == 409 and _reason(old) == "gift_expired"
    assert redeemed.status_code == 200 and redeemed.json()["credits"] == 25
    assert twice.status_code == 409 and _reason(twice) == "gift_already_claimed"

    async with account_client(db_session, _settings()) as other:
        await sign_in(other, "other@example.com")
        second = await other.post("/gifts/redeem", json={"code": "FRIENDS-25"}, headers=csrf(other))
    async with account_client(db_session, _settings()) as third:
        await sign_in(third, "third@example.com")
        full = await third.post("/gifts/redeem", json={"code": "FRIENDS-25"}, headers=csrf(third))
    assert second.status_code == 200
    assert full.status_code == 409 and _reason(full) == "gift_all_taken"


async def test_a_gift_is_once_per_google_account_even_after_the_account_is_deleted(
    db_session: AsyncSession,
) -> None:
    gift = await _gift(db_session)
    first = User(email="g@example.com", google_sub="g-77", acknowledgements=[])
    db_session.add(first)
    await db_session.flush()
    await gifts.claim(db_session, gift.id, first)
    # The account is deleted (its claim keeps the Google account), and the same Google
    # account signs up again.
    await db_session.execute(delete(CreditEntry).where(CreditEntry.user_id == first.id))
    await db_session.delete(first)
    await db_session.flush()
    claim = await db_session.scalar(
        select(CreditGiftClaim).where(CreditGiftClaim.gift_id == gift.id)
    )
    assert claim is not None and claim.user_id is None and claim.google_sub == "g-77"
    again = User(email="g@example.com", google_sub="g-77", acknowledgements=[])
    db_session.add(again)
    await db_session.flush()

    assert await gifts.available_for(db_session, again) is None
    with pytest.raises(GiftUnavailableError) as refused:
        await gifts.claim(db_session, gift.id, again)
    assert refused.value.details["reason"] == "gift_already_claimed"


async def test_admins_are_never_offered_a_gift(db_session: AsyncSession) -> None:
    gift = await _gift(db_session)
    admin = User(email=ADMIN, role=UserRole.admin, acknowledgements=[])
    db_session.add(admin)
    await db_session.flush()
    assert await gifts.available_for(db_session, admin) is None
    with pytest.raises(GiftUnavailableError) as refused:
        await gifts.claim(db_session, gift.id, admin)
    assert refused.value.details["reason"] == "gift_not_for_admins"


async def test_fifty_one_parallel_accepts_of_fifty_gifts_give_exactly_fifty(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with committed_sessionmaker() as session:
        gift = await _gift(session, max_claims=50)
        users = [
            User(email=f"race-{index}@example.com", acknowledgements=[]) for index in range(51)
        ]
        session.add_all(users)
        await session.commit()
        gift_id, user_ids = gift.id, [user.id for user in users]

    async def accept(user_id: uuid.UUID) -> str:
        async with committed_sessionmaker() as session:
            user = await session.get(User, user_id)
            assert user is not None
            try:
                await gifts.claim(session, gift_id, user)
            except GiftUnavailableError as error:
                return str(error.details["reason"])
            return "claimed"

    try:
        outcomes = await asyncio.gather(*(accept(user_id) for user_id in user_ids))
        assert outcomes.count("claimed") == 50
        assert outcomes.count("gift_all_taken") == 1
        async with committed_sessionmaker() as session:
            stored = await session.get(CreditGift, gift_id)
            claims = await session.scalar(
                select(func.count()).where(CreditGiftClaim.gift_id == gift_id)
            )
            entries = await session.scalar(
                select(func.count()).where(
                    CreditEntry.kind == CreditEntryKind.gift, CreditEntry.user_id.in_(user_ids)
                )
            )
            assert stored is not None and stored.claims_count == 50
            assert (claims, entries) == (50, 50)
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(CreditGiftClaim).where(CreditGiftClaim.gift_id == gift_id))
            await session.execute(
                delete(AdminAuditEntry).where(AdminAuditEntry.target_id == str(gift_id))
            )
            await session.execute(delete(CreditGift).where(CreditGift.id == gift_id))
            await session.execute(delete(CreditEntry).where(CreditEntry.user_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()


# --- The admin panel ------------------------------------------------------------------------


@pytest.fixture
async def admin(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    db_session.add(User(email=ADMIN, display_name="Root", role=UserRole.admin, acknowledgements=[]))
    await db_session.flush()
    async with account_client(db_session, _settings()) as client:
        response = await client.post("/auth/admin/dev-login", json={"email": ADMIN})
        assert response.status_code == 200, response.text
        yield client


def _headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["admin_csrf"], "Origin": ADMIN_ORIGIN}


async def test_the_admin_routes_do_not_exist_without_an_admin_session(
    stranger: AsyncClient,
) -> None:
    for method, path in (
        ("GET", "/admin/gifts"),
        ("POST", "/admin/gifts"),
        ("PATCH", f"/admin/gifts/{uuid.uuid4()}"),
        ("GET", f"/admin/gifts/{uuid.uuid4()}/claims"),
        ("GET", f"/admin/gifts/{uuid.uuid4()}/claims.csv"),
    ):
        response = await stranger.request(method, path, json={}, headers=csrf(stranger))
        assert response.status_code == 404, (method, path)


async def test_the_seeded_launch_gift_waits_inactive(admin: AsyncClient) -> None:
    listed = (await admin.get("/admin/gifts")).json()
    launch = next(gift for gift in listed if gift["name"]["en"].startswith("Launch gift"))
    assert (launch["kind"], launch["credits"], launch["max_claims"], launch["is_active"]) == (
        "first_n",
        250,
        50,
        False,
    )


async def test_an_admin_creates_pauses_and_edits_a_gift_with_an_audit_trail(
    admin: AsyncClient, db_session: AsyncSession, stranger: AsyncClient
) -> None:
    created = await admin.post(
        "/admin/gifts",
        json={
            "name": {"en": "Beta friends", "az": "Beta dostları"},
            "credits": 100,
            "kind": "code",
            "code": "beta-friends",
            "max_claims": 3,
            "is_active": True,
        },
        headers=_headers(admin),
    )
    assert created.status_code == 201, created.text
    gift = created.json()
    assert gift["code"] == "BETA-FRIENDS" and gift["remaining"] == 3
    taken = await admin.post(
        "/admin/gifts",
        json={"name": {"en": "x", "az": "x"}, "credits": 1, "kind": "code", "code": "BETA-FRIENDS"},
        headers=_headers(admin),
    )
    assert taken.status_code == 422

    redeemed = await stranger.post(
        "/gifts/redeem", json={"code": "BETA-FRIENDS"}, headers=csrf(stranger)
    )
    assert redeemed.status_code == 200
    path = f"/admin/gifts/{gift['id']}"
    locked = await admin.patch(path, json={"credits": 500}, headers=_headers(admin))
    below = await admin.patch(path, json={"max_claims": None}, headers=_headers(admin))
    paused = await admin.patch(path, json={"is_active": False}, headers=_headers(admin))
    edited = await admin.patch(
        path,
        json={"max_claims": 10, "name": {"en": "Beta friends 2", "az": "Beta dostları 2"}},
        headers=_headers(admin),
    )
    assert locked.status_code == 409 and _reason(locked) == "gift_has_claims"
    assert below.status_code == 200  # a code gift may have no limit
    assert paused.json()["is_active"] is False
    assert edited.json()["remaining"] == 9 and edited.json()["total_credits"] == 100
    shrink = await admin.patch(path, json={"max_claims": 0}, headers=_headers(admin))
    assert shrink.status_code == 422

    claims = (await admin.get(f"{path}/claims")).json()
    assert [claim["email"] for claim in claims] == [STRANGER]
    exported = await admin.get(f"{path}/claims.csv")
    assert exported.headers["content-type"].startswith("text/csv")
    assert STRANGER in exported.text
    actions = list(
        await db_session.scalars(
            select(AdminAuditEntry.action)
            .where(AdminAuditEntry.target_id == gift["id"])
            .order_by(AdminAuditEntry.created_at, AdminAuditEntry.action)
        )
    )
    assert set(actions) == {"gift.created", "gift.claimed", "gift.updated", "gift.paused"}
