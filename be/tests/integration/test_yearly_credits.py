"""fix/yearly-credits: a yearly subscription gets its plan's monthly credits every month, on
the same day of the month as its period's start, the monthly credits left expiring first,
exactly like a monthly plan; lasting credits (packs, gifts) never move. Payments and credits
are high-risk, so: twelve grants a year, never two in one month (a rerun, a crash, two
sweeps at once), and none once the subscription stops giving access."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    BillingInterval,
    BillingProviderName,
    CreditBucket,
    CreditEntryKind,
    SubscriptionStatus,
)
from app.db.models.billing import CreditEntry, Plan, PlanPrice, Subscription
from app.db.models.user import User
from app.providers.billing import FakeBillingProvider
from app.services import billing_service, credits
from tests.accounts import account_client, account_settings, csrf, sign_in

SECRET = "fake-billing-webhook-secret"  # noqa: S105 (a test value)
GRACE_DAYS = 7
STARTER_MONTHLY = 1200
CREATOR_MONTHLY = 3500
PACK_CREDITS = 700


@pytest.fixture
async def api(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    settings = account_settings(
        billing_provider="fake",
        billing_grace_days=GRACE_DAYS,
        fake_billing_webhook_secret=SecretStr(SECRET),
    )
    async with account_client(db_session, settings) as client:
        await sign_in(client)
        yield client


def _fake() -> FakeBillingProvider:
    return FakeBillingProvider(webhook_secret=SECRET, app_base_url="http://app.test")


async def _yearly_price_id(api: AsyncClient, plan: str) -> str:
    for item in (await api.get("/billing/catalog")).json()["plans"]:
        if item["code"] == plan:
            return str(next(p["id"] for p in item["prices"] if p["interval"] == "year"))
    raise AssertionError(plan)


async def _subscribe_yearly(
    api: AsyncClient, db_session: AsyncSession, plan: str = "starter"
) -> Subscription:
    started = await api.post(
        "/billing/checkout",
        json={"plan_price_id": await _yearly_price_id(api, plan)},
        headers=csrf(api),
    )
    assert started.status_code == 200, started.text
    done = await api.post(
        f"/billing/fake/sessions/{started.json()['session_id']}/complete",
        json={"outcome": "succeeds"},
        headers=csrf(api),
    )
    assert done.status_code == 200 and done.json()["status"] == "completed", done.text
    user_id = uuid.UUID((await api.get("/auth/me")).json()["id"])
    subscription = await billing_service.live_subscription(db_session, user_id)
    assert subscription is not None
    return subscription


def _month(subscription: Subscription, months: int) -> datetime:
    """The start of the subscription's credit month `months` (0: the period's start)."""
    return billing_service.add_months(subscription.current_period_start.astimezone(UTC), months)


async def _sweep(session: AsyncSession, now: datetime) -> int:
    """What the billing sweep does (`grant_yearly_months`), on the rolled-back session."""
    granted = 0
    for subscription_id in await billing_service.yearly_months_due(session, now=now):
        if await billing_service.grant_yearly_month(session, subscription_id, now=now):
            granted += 1
    return granted


async def _entries(
    session: AsyncSession, user_id: uuid.UUID, kind: CreditEntryKind
) -> list[CreditEntry]:
    return list(
        await session.scalars(
            select(CreditEntry).where(CreditEntry.user_id == user_id, CreditEntry.kind == kind)
        )
    )


async def _grant_months(session: AsyncSession, subscription: Subscription) -> list[datetime]:
    """The credit months granted to the subscription, in order."""
    rows = await session.scalars(
        select(CreditEntry.period_start)
        .where(
            CreditEntry.subscription_id == subscription.id,
            CreditEntry.kind == CreditEntryKind.grant_monthly,
            CreditEntry.period_start.is_not(None),
        )
        .order_by(CreditEntry.period_start)
    )
    return [value.astimezone(UTC) for value in rows if value is not None]


async def _user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id, populate_existing=True)
    assert user is not None
    return user


async def _add_pack_credits(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Lasting credits that no monthly grant or expiry may touch; returns the lasting total."""
    await credits.grant(session, user_id, PACK_CREDITS, kind=CreditEntryKind.purchase)
    return (await _user(session, user_id)).credits_lasting


# --- Every month of the year -----------------------------------------------------------------


async def test_a_yearly_plan_grants_its_monthly_credits_twelve_times_a_year(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session)
    user_id = subscription.user_id
    lasting = await _add_pack_credits(db_session, user_id)
    assert (await _user(db_session, user_id)).credits_monthly == STARTER_MONTHLY

    left_each_month = []
    for month in range(1, 12):
        # Some of the month's credits are used; the rest expire at the next month's start.
        spent = 100 * month
        assert await credits.deduct(db_session, user_id, spent, kind=CreditEntryKind.charge) == (
            spent
        )
        left_each_month.append(STARTER_MONTHLY - spent)

        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 1

        user = await _user(db_session, user_id)
        assert user.credits_monthly == STARTER_MONTHLY
        assert user.credits_lasting == lasting
        expired = await _entries(db_session, user_id, CreditEntryKind.expire)
        assert sorted(entry.delta for entry in expired) == sorted(-left for left in left_each_month)
        assert all(entry.bucket is CreditBucket.monthly for entry in expired)

    # Twelve grants, one per month, each on the period's day of the month at its time.
    months = await _grant_months(db_session, subscription)
    assert months == [_month(subscription, month) for month in range(12)]
    start = subscription.current_period_start.astimezone(UTC)
    for value in months:
        assert value.time() == start.time()
        # The period's day, or the month's last day when the month is shorter.
        is_last_day = (value + timedelta(days=1)).day == 1
        assert value.day == start.day or (value.day < start.day and is_last_day)
    grants = await _entries(db_session, user_id, CreditEntryKind.grant_monthly)
    assert [entry.delta for entry in grants] == [STARTER_MONTHLY] * 12

    # The last month runs to the period's end; after it, only the renewal grants.
    end = subscription.current_period_end
    assert await _sweep(db_session, end - timedelta(minutes=1)) == 0
    assert await _sweep(db_session, end + timedelta(days=3)) == 0
    assert len(await _grant_months(db_session, subscription)) == 12

    # The renewal grants the new year's first month once; the sweep then goes on from there.
    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )
    assert subscription.current_period_start >= end
    assert len(await _grant_months(db_session, subscription)) == 13
    assert await _sweep(db_session, _month(subscription, 1) + timedelta(hours=1)) == 1
    assert (await _user(db_session, user_id)).credits_lasting == lasting


async def test_a_monthly_plan_gets_nothing_from_the_sweep(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    catalog = (await api.get("/billing/catalog")).json()["plans"]
    starter = next(plan for plan in catalog if plan["code"] == "starter")
    monthly = next(str(price["id"]) for price in starter["prices"] if price["interval"] == "month")
    started = await api.post(
        "/billing/checkout", json={"plan_price_id": monthly}, headers=csrf(api)
    )
    await api.post(
        f"/billing/fake/sessions/{started.json()['session_id']}/complete",
        json={"outcome": "succeeds"},
        headers=csrf(api),
    )
    user_id = uuid.UUID((await api.get("/auth/me")).json()["id"])
    subscription = await billing_service.live_subscription(db_session, user_id)
    assert subscription is not None
    days = (1, 15, 28, 29)
    for day in days:
        assert (
            await _sweep(db_session, subscription.current_period_start + timedelta(days=day)) == 0
        )

    # Switched to the yearly price: the fake provider keeps the 30-day period until the
    # renewal, and a period no longer than a month has no later months.
    switched = await api.post(
        "/billing/subscription/change",
        json={"plan_price_id": await _yearly_price_id(api, "starter")},
        headers=csrf(api),
    )
    assert switched.status_code == 200 and switched.json()["applies"] == "now", switched.text
    await db_session.refresh(subscription)
    for day in days:
        assert (
            await _sweep(db_session, subscription.current_period_start + timedelta(days=day)) == 0
        )
    assert len(await _grant_months(db_session, subscription)) == 1


# --- Never twice ------------------------------------------------------------------------------


async def test_a_rerun_in_the_same_month_grants_nothing_more(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session)
    third = _month(subscription, 3)

    assert await _sweep(db_session, third + timedelta(minutes=1)) == 1
    assert await _sweep(db_session, third + timedelta(minutes=2)) == 0
    assert await _sweep(db_session, third + timedelta(days=20)) == 0
    # The month's grant is also refused when asked for directly.
    assert not await billing_service.grant_yearly_month(
        db_session, subscription.id, now=third + timedelta(days=1)
    )
    # A month the sweep missed is not granted afterwards: the current month is (the missed
    # month's credits would expire at once).
    assert await _sweep(db_session, _month(subscription, 6) + timedelta(minutes=1)) == 1

    assert await _grant_months(db_session, subscription) == [
        _month(subscription, 0),
        third,
        _month(subscription, 6),
    ]
    assert (await _user(db_session, subscription.user_id)).credits_monthly == STARTER_MONTHLY


async def _committed_yearly_subscription(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID, datetime]:
    """A starter yearly subscription, committed (a real crash and real concurrent sweeps
    need real transactions): the 31st of January, so February's month starts on the 28th."""
    start = datetime(2031, 1, 31, 9, 15, tzinfo=UTC)
    async with sessionmaker() as session:
        price_id = await session.scalar(
            select(PlanPrice.id)
            .join(Plan, Plan.id == PlanPrice.plan_id)
            .where(Plan.code == "starter", PlanPrice.interval == BillingInterval.year)
            .order_by(PlanPrice.created_at.desc())
            .limit(1)
        )
        assert price_id is not None
        user = User(
            email=f"yearly-{uuid.uuid4().hex[:10]}@example.com",
            google_sub=f"sub-{uuid.uuid4().hex}",
            acknowledgements=[],
        )
        session.add(user)
        await session.flush()
        subscription = Subscription(
            user_id=user.id,
            provider=BillingProviderName.fake,
            external_id=f"sub_yearly_{uuid.uuid4().hex[:16]}",
            plan_price_id=price_id,
            status=SubscriptionStatus.active,
            current_period_start=start,
            current_period_end=start + timedelta(days=365),
            cancel_at_period_end=False,
        )
        session.add(subscription)
        await session.commit()
        return user.id, subscription.id, start


async def _committed_cleanup(
    sessionmaker: async_sessionmaker[AsyncSession], user_id: uuid.UUID, subscription_id: uuid.UUID
) -> None:
    async with sessionmaker() as session:
        await session.execute(delete(CreditEntry).where(CreditEntry.user_id == user_id))
        await session.execute(delete(Subscription).where(Subscription.id == subscription_id))
        await session.execute(delete(User).where(User.id == user_id))
        await session.commit()


async def _committed_grants(
    sessionmaker: async_sessionmaker[AsyncSession], user_id: uuid.UUID
) -> tuple[list[datetime], list[int], int]:
    """The granted months, the expiries, and the monthly balance, as committed."""
    async with sessionmaker() as session:
        grants = await session.scalars(
            select(CreditEntry.period_start)
            .where(
                CreditEntry.user_id == user_id,
                CreditEntry.kind == CreditEntryKind.grant_monthly,
            )
            .order_by(CreditEntry.period_start)
        )
        expiries = await session.scalars(
            select(CreditEntry.delta).where(
                CreditEntry.user_id == user_id, CreditEntry.kind == CreditEntryKind.expire
            )
        )
        user = await session.get(User, user_id)
        assert user is not None
        return (
            [value.astimezone(UTC) for value in grants if value is not None],
            list(expiries),
            user.credits_monthly,
        )


async def test_a_crash_in_the_middle_of_a_grant_leaves_nothing_and_the_rerun_grants_once(
    committed_sessionmaker: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, subscription_id, _ = await _committed_yearly_subscription(committed_sessionmaker)
    original_grant = credits.grant

    async def grant_then_crash(*args: Any, **kwargs: Any) -> CreditEntry | None:
        """The grant is written, then the process dies before the sweep commits."""
        entry = await original_grant(*args, **kwargs)
        if kwargs.get("kind") is CreditEntryKind.grant_monthly:
            raise RuntimeError("crash after the grant was written")
        return entry

    february = datetime(2031, 2, 28, 9, 15, tzinfo=UTC)
    march = datetime(2031, 3, 31, 9, 15, tzinfo=UTC)
    try:
        assert (
            await billing_service.grant_yearly_months(
                committed_sessionmaker, now=february + timedelta(minutes=1)
            )
            == 1
        )
        assert await _committed_grants(committed_sessionmaker, user_id) == (
            [february],
            [],
            STARTER_MONTHLY,
        )

        # March's grant crashes after its expiry and grant were written: both roll back.
        monkeypatch.setattr(credits, "grant", grant_then_crash)
        assert (
            await billing_service.grant_yearly_months(
                committed_sessionmaker, now=march + timedelta(minutes=1)
            )
            == 0
        )
        assert await _committed_grants(committed_sessionmaker, user_id) == (
            [february],
            [],
            STARTER_MONTHLY,
        )

        # The next sweep grants March once; every later one grants nothing.
        monkeypatch.setattr(credits, "grant", original_grant)
        assert (
            await billing_service.grant_yearly_months(
                committed_sessionmaker, now=march + timedelta(minutes=2)
            )
            == 1
        )
        for minutes in (3, 60, 60 * 24 * 10):
            assert (
                await billing_service.grant_yearly_months(
                    committed_sessionmaker, now=march + timedelta(minutes=minutes)
                )
                == 0
            )
        assert await _committed_grants(committed_sessionmaker, user_id) == (
            [february, march],
            [-STARTER_MONTHLY],
            STARTER_MONTHLY,
        )
    finally:
        await _committed_cleanup(committed_sessionmaker, user_id, subscription_id)


async def test_two_sweeps_at_once_grant_a_month_once(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    user_id, subscription_id, _ = await _committed_yearly_subscription(committed_sessionmaker)
    april = datetime(2031, 4, 30, 9, 15, tzinfo=UTC)
    try:
        granted = 0
        for round_minutes in (5, 6, 7):
            counts = await asyncio.gather(
                *(
                    billing_service.grant_yearly_months(
                        committed_sessionmaker, now=april + timedelta(minutes=round_minutes)
                    )
                    for _ in range(4)
                )
            )
            granted += sum(counts)
        assert granted == 1
        assert await _committed_grants(committed_sessionmaker, user_id) == (
            [april],
            [],
            STARTER_MONTHLY,
        )
    finally:
        await _committed_cleanup(committed_sessionmaker, user_id, subscription_id)


# --- When the subscription stops giving access -------------------------------------------------


async def test_a_mid_year_cancellation_stops_every_later_grant(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session)
    lasting = await _add_pack_credits(db_session, subscription.user_id)
    for month in range(1, 5):
        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 1

    # Cancelled now (an admin's "cancel now", or the provider's): access ends at once.
    fake = _fake()
    state = await billing_service.subscription_state(db_session, fake, subscription)
    await billing_service.deliver(
        db_session, fake, await fake.cancel_now(state), grace_days=GRACE_DAYS
    )
    assert subscription.status is SubscriptionStatus.canceled

    for month in range(5, 12):
        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 0
        assert not await billing_service.grant_yearly_month(
            db_session, subscription.id, now=_month(subscription, month) + timedelta(days=1)
        )
    assert await _grant_months(db_session, subscription) == [
        _month(subscription, month) for month in range(5)
    ]
    user = await _user(db_session, subscription.user_id)
    assert user.plan_id is None and user.credits_lasting == lasting


async def test_a_cancellation_at_the_period_s_end_keeps_the_paid_year_s_months(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session)
    for month in range(1, 5):
        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 1

    cancelled = await api.post("/billing/subscription/cancel", headers=csrf(api))
    assert cancelled.status_code == 200 and cancelled.json()["subscription"]["cancel_at_period_end"]

    # The year was paid: its plan and its months run to the period's end, and no further.
    for month in range(5, 12):
        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 1
    assert await _sweep(db_session, subscription.current_period_end + timedelta(days=2)) == 0
    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )
    assert subscription.status is SubscriptionStatus.canceled
    assert await _sweep(db_session, _month(subscription, 13) + timedelta(minutes=1)) == 0
    assert len(await _grant_months(db_session, subscription)) == 12


async def test_a_paused_subscription_gets_nothing_until_it_is_back(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session)
    fake = _fake()
    assert await _sweep(db_session, _month(subscription, 1) + timedelta(minutes=1)) == 1

    state = await billing_service.subscription_state(db_session, fake, subscription)
    await billing_service.deliver(db_session, fake, await fake.pause(state), grace_days=GRACE_DAYS)
    assert subscription.status is SubscriptionStatus.paused
    for month in (2, 3):
        assert await _sweep(db_session, _month(subscription, month) + timedelta(minutes=1)) == 0

    state = await billing_service.subscription_state(db_session, fake, subscription)
    await billing_service.deliver(
        db_session, fake, await fake.resume_paused(state), grace_days=GRACE_DAYS
    )
    assert await _sweep(db_session, _month(subscription, 4) + timedelta(minutes=1)) == 1
    assert await _grant_months(db_session, subscription) == [
        _month(subscription, 0),
        _month(subscription, 1),
        _month(subscription, 4),
    ]


# --- Upgrades inside a yearly period -----------------------------------------------------------


async def test_an_upgrade_tops_up_this_month_and_later_months_use_the_new_plan(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    subscription = await _subscribe_yearly(api, db_session, "starter")
    assert await _sweep(db_session, _month(subscription, 3) + timedelta(minutes=1)) == 1
    await credits.deduct(db_session, subscription.user_id, 200, kind=CreditEntryKind.charge)

    changed = await api.post(
        "/billing/subscription/change",
        json={"plan_price_id": await _yearly_price_id(api, "creator")},
        headers=csrf(api),
    )
    assert changed.status_code == 200 and changed.json()["applies"] == "now", changed.text

    # This month: the difference to the new plan, on top of what is left.
    user = await _user(db_session, subscription.user_id)
    assert user.credits_monthly == STARTER_MONTHLY - 200 + CREATOR_MONTHLY - STARTER_MONTHLY
    # Next month: the new plan's credits, the rest expiring.
    await db_session.refresh(subscription)
    assert await _sweep(db_session, _month(subscription, 4) + timedelta(minutes=1)) == 1
    user = await _user(db_session, subscription.user_id)
    assert user.credits_monthly == CREATOR_MONTHLY
