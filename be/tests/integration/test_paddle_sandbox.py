"""M52 B5: Paddle's own webhooks, recorded in the sandbox on 2026-11-25
(`tests/fixtures/paddle/`, one file per flow) and replayed through the webhook route at
today's date: a declined card then a paid one, an upgrade, a downgrade and "Keep this plan",
cancel at the period's end and resume, cancel now, the founding coupon, full and partial
refunds. Every event is applied once (a resend is a no-op; a checkout's events arriving
together are serialised), a bad or stale signature is refused, a refund takes back only
bought credits, and Paddle's refusals answer 502. Nothing leaves the process: Paddle's API
is a stub."""

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.enums import (
    CreditBucket,
    CreditEntryKind,
    EmailKind,
    JobStatus,
    JobType,
    NotificationEvent,
    SubscriptionStatus,
    TransactionKind,
    TransactionStatus,
)
from app.db.models.billing import (
    BillingCustomer,
    BillingEvent,
    BillingTransaction,
    Coupon,
    CreditEntry,
    CreditPack,
    Plan,
    PlanPrice,
    Subscription,
)
from app.db.models.email import EmailMessage
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.user import User
from app.providers.billing import SIGNATURE_HEADER, sign
from app.providers.paddle_billing import PaddleBillingProvider
from app.services import billing_service, credits
from tests.accounts import account_client, account_settings, csrf, sign_in
from tests.fakes.paddle_http import PaddleStub, error

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "paddle"
API_KEY = "pdl_sdbx_apikey_m52_0123456789abcdef"
SECRET = "pdl_ntfset_m52_test_secret"  # noqa: S105 (a test value)
CLIENT_TOKEN = "test_m52_client_token"  # noqa: S105 (a test value)
GRACE_DAYS = 7

# The sandbox catalog the events name (written by `scripts/paddle_sync_catalog.py`).
PRICES = {
    ("starter", "month"): "pri_014hswvk7sdm8y0x0pyekp87ec",
    ("starter", "year"): "pri_01s7qrjn8yd92n5a5ypzvtjkyh",
    ("creator", "month"): "pri_0108jpkfvcwh8sxj5p5g3d3dwr",
    ("creator", "year"): "pri_01mxr0w9ytkhf66z2m36vhssax",
    ("pro", "month"): "pri_01jtxfxcamxvedq3sqzn0mgghh",
    ("pro", "year"): "pri_01adqqcv3080fjvkgrxp5w8c4g",
}
PACKS = {"credits_1000": "pri_01exys4870vj6znnw4zfg5hepa"}
PACK_10000 = "pri_01q6m4mf3q88y6v4qk1x88emdw"
FOUNDING_DISCOUNT = "dsc_01tks5nhd2zf9ks40fc5gwzwjs"

_TIME = re.compile(r'"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)"')


# --- Recorded events -----------------------------------------------------------------------------


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def recorded(flow: str, **values: str) -> list[dict[str, Any]]:
    """A recorded flow's events with our ids in its placeholders (`{{user_id}}`,
    `{{checkout_session_id}}`), every time moved so the first event happened a minute ago
    (order and gaps kept). A placeholder left as it is names nothing we know."""
    text = (FIXTURES / f"{flow}.json").read_text()
    for name, value in values.items():
        text = text.replace("{{" + name + "}}", value)
    events: list[dict[str, Any]] = json.loads(text)["events"]
    shift = datetime.now(UTC) - timedelta(minutes=1) - _parse(events[0]["occurred_at"])
    moved = _TIME.sub(lambda match: f'"{_iso(_parse(match.group(1)) + shift)}"', json.dumps(events))
    return cast(list[dict[str, Any]], json.loads(moved))


def _signed(
    event: dict[str, Any], *, secret: str = SECRET, at: datetime | None = None
) -> tuple[dict[str, str], bytes]:
    body = json.dumps(event).encode()
    moment = at or datetime.now(UTC)
    return {SIGNATURE_HEADER: sign(secret, body, int(moment.timestamp()))}, body


async def post(api: AsyncClient, event: dict[str, Any]) -> Response:
    headers, body = _signed(event)
    return await api.post("/billing/webhooks/paddle", content=body, headers=headers)


async def deliver(api: AsyncClient, db_session: AsyncSession, *events: dict[str, Any]) -> None:
    """Paddle sends each event once; each is stored and applied without an error."""
    for event in events:
        response = await post(api, event)
        assert response.status_code == 200, response.text
        assert response.json() == {"is_duplicate": False}
        stored = await db_session.scalar(
            select(BillingEvent).where(BillingEvent.event_id == event["event_id"])
        )
        assert stored is not None and stored.error_message is None, (
            event["event_type"],
            stored.error_message if stored else None,
        )


# --- The app with Paddle -------------------------------------------------------------------------


def _settings() -> Settings:
    return account_settings(
        billing_provider="paddle",
        billing_grace_days=GRACE_DAYS,
        paddle_api_key=SecretStr(API_KEY),
        paddle_webhook_secret=SecretStr(SECRET),
        paddle_client_token=CLIENT_TOKEN,
        paddle_environment="sandbox",
    )


def _paddle(stub: PaddleStub) -> PaddleBillingProvider:
    return PaddleBillingProvider(
        api_key=API_KEY,
        webhook_secret=SECRET,
        client_token=CLIENT_TOKEN,
        environment="sandbox",
        app_base_url="http://app.test",
        transport=stub.transport,
    )


def _use_stub(client: AsyncClient, stub: PaddleStub) -> None:
    app = cast(FastAPI, client._transport.app)  # type: ignore[attr-defined]
    app.state.billing_provider = _paddle(stub)


async def _set_up_catalog(session: AsyncSession) -> None:
    """The sandbox's price ids on our catalog, and the 10,000-credit pack (a code with a
    hyphen, as the admin panel makes them now)."""
    rows = await session.execute(
        select(PlanPrice, Plan).join(Plan, Plan.id == PlanPrice.plan_id).where(PlanPrice.is_active)
    )
    for price, plan in rows.all():
        external = PRICES.get((plan.code, price.interval.value))
        if external is not None:
            price.provider_price_ids = {**price.provider_price_ids, "paddle": external}
    for pack in await session.scalars(select(CreditPack)):
        if pack.code in PACKS:
            pack.provider_price_ids = {**pack.provider_price_ids, "paddle": PACKS[pack.code]}
    session.add(
        CreditPack(
            code="credits-10000",
            name={"en": "10,000 credits", "az": "10 000 kredit"},
            credits=10_000,
            amount_usd=Decimal("99.00"),
            provider_price_ids={"paddle": PACK_10000},
            sort=9,
        )
    )
    await session.flush()


@pytest.fixture
def stub() -> PaddleStub:
    return PaddleStub()


@pytest.fixture
async def api(db_session: AsyncSession, stub: PaddleStub) -> AsyncIterator[AsyncClient]:
    await _set_up_catalog(db_session)
    async with account_client(db_session, _settings()) as client:
        _use_stub(client, stub)
        await sign_in(client)
        yield client


async def _user_id(api: AsyncClient) -> str:
    return str((await api.get("/auth/me")).json()["id"])


async def _me(api: AsyncClient) -> dict[str, Any]:
    response = await api.get("/billing/me")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


async def _price_id(session: AsyncSession, plan: str, interval: str = "month") -> str:
    price = await session.scalar(
        select(PlanPrice)
        .join(Plan, Plan.id == PlanPrice.plan_id)
        .where(Plan.code == plan, PlanPrice.interval == interval, PlanPrice.is_active)
    )
    assert price is not None
    return str(price.id)


async def _payment(session: AsyncSession, external_id: str) -> BillingTransaction:
    payment = await session.scalar(
        select(BillingTransaction)
        .where(BillingTransaction.external_id == external_id)
        .execution_options(populate_existing=True)
    )
    assert payment is not None
    return payment


async def _deltas(session: AsyncSession, user_id: str, kind: CreditEntryKind) -> list[int]:
    found = await session.scalars(
        select(CreditEntry.delta).where(
            CreditEntry.user_id == uuid.UUID(user_id), CreditEntry.kind == kind
        )
    )
    return sorted(found)


async def _checkout(
    api: AsyncClient, session: AsyncSession, plan: str, interval: str = "month", **extra: str
) -> Response:
    return await api.post(
        "/billing/checkout",
        json={"plan_price_id": await _price_id(session, plan, interval), **extra},
        headers=csrf(api),
    )


# --- Checkout, signatures, resends ---------------------------------------------------------------


async def test_a_declined_card_then_a_paid_one_completes_the_checkout_once(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    started = await _checkout(api, db_session, "starter")
    assert started.status_code == 200, started.text
    start = started.json()
    assert start["kind"] == "paddle_overlay"
    assert start["price_id"] == PRICES[("starter", "month")]
    assert stub.requests == []  # the overlay is Paddle.js's; our API asked Paddle nothing
    user_id = await _user_id(api)
    events = recorded(
        "starter_declined_then_paid_then_refunded",
        user_id=user_id,
        checkout_session_id=start["session_id"],
    )
    declined, paid = events[:2], events[2:5]
    assert [event["event_type"] for event in declined] == ["transaction.payment_failed"] * 2

    await deliver(api, db_session, *declined)

    checkout = f"/billing/checkout/{start['session_id']}"
    assert (await api.get(checkout)).json()["status"] == "failed"
    assert (await _payment(db_session, "txn_01j6c1drxvar2gvz8jp0jjrdwh")).status is (
        TransactionStatus.failed
    )
    assert (await _me(api))["plan_code"] == "free"

    # The buyer tries a card that works, on the same Paddle transaction.
    await deliver(api, db_session, *paid)

    assert (await api.get(checkout)).json()["status"] == "completed"
    me = await _me(api)
    assert me["plan_code"] == "starter" and me["subscription"]["status"] == "active"
    assert me["credits"]["monthly"] == 1200
    payment = await _payment(db_session, "txn_01j6c1drxvar2gvz8jp0jjrdwh")
    assert payment.status is TransactionStatus.completed
    assert payment.amount_usd == Decimal("12.00")
    subscription = await billing_service.live_subscription(db_session, uuid.UUID(user_id))
    assert subscription is not None and payment.subscription_id == subscription.id

    # Paddle resends every event: nothing changes.
    for event in events[:5]:
        response = await post(api, event)
        assert response.status_code == 200 and response.json() == {"is_duplicate": True}
    # A failure of an earlier attempt reported late never takes a paid payment back.
    await deliver(api, db_session, {**declined[0], "event_id": "evt_m52_late_failure"})

    assert (await _payment(db_session, payment.external_id)).status is TransactionStatus.completed
    assert (await api.get(checkout)).json()["status"] == "completed"
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200]
    assert (await _me(api))["credits"] == me["credits"]


async def test_a_bad_stale_or_altered_signature_is_refused_and_stores_nothing(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    event = recorded("pack_1000_refunded", user_id=await _user_id(api))[0]
    good_headers, body = _signed(event)
    attempts = [
        _signed(event, secret="pdl_ntfset_someone_else"),  # noqa: S106 (a test value)
        _signed(event, at=datetime.now(UTC) - timedelta(minutes=6)),
        (good_headers, body.replace(b'"1200"', b'"1"')),
        ({}, body),
    ]

    for headers, sent in attempts:
        response = await api.post("/billing/webhooks/paddle", content=sent, headers=headers)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "bad_signature"

    stored = await db_session.scalar(
        select(BillingEvent).where(BillingEvent.event_id == event["event_id"])
    )
    assert stored is None
    assert (await api.get("/billing/transactions")).json()["items"] == []
    # The fake provider's route does not exist on a Paddle server.
    fake = await api.post("/billing/webhooks/fake", content=body, headers=good_headers)
    assert fake.status_code == 404


async def test_a_checkouts_events_arriving_together_are_applied_once(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Paddle sent `subscription.created`, `subscription.activated`, and
    `transaction.completed` of one checkout within milliseconds; two of them both inserted
    the subscription (one answered 500) until the provider lock serialised them."""
    paddle = _paddle(PaddleStub())
    async with committed_sessionmaker() as session:
        price = await session.get(PlanPrice, uuid.UUID(await _price_id(session, "starter")))
        assert price is not None
        previous_ids = dict(price.provider_price_ids)
        price.provider_price_ids = {**previous_ids, "paddle": PRICES[("starter", "month")]}
        user = User(email="m52-race@example.com", acknowledgements=[])
        session.add(user)
        await session.commit()
        user_id, price_id = user.id, price.id
    events = recorded("starter_declined_then_paid_then_refunded", user_id=str(user_id))[2:5]

    async def receive(event: dict[str, Any]) -> billing_service.WebhookResult:
        headers, body = _signed(event)
        async with committed_sessionmaker() as session:
            result = await billing_service.handle_webhook(
                session, paddle, headers, body, grace_days=GRACE_DAYS
            )
            await session.commit()
            return result

    try:
        results = await asyncio.gather(*(receive(event) for event in events))

        assert [(result.is_duplicate, result.error) for result in results] == [(False, None)] * 3
        async with committed_sessionmaker() as session:
            subscriptions = list(
                await session.scalars(select(Subscription).where(Subscription.user_id == user_id))
            )
            assert len(subscriptions) == 1
            assert subscriptions[0].status is SubscriptionStatus.active
            payment = await _payment(session, "txn_01j6c1drxvar2gvz8jp0jjrdwh")
            assert payment.subscription_id == subscriptions[0].id
            assert await _deltas(session, str(user_id), CreditEntryKind.grant_monthly) == [1200]
    finally:
        async with committed_sessionmaker() as session:
            for model in (CreditEntry, BillingTransaction, Subscription, BillingCustomer):
                await session.execute(delete(model).where(model.user_id == user_id))
            await session.execute(
                delete(BillingEvent).where(
                    BillingEvent.event_id.in_([event["event_id"] for event in events])
                )
            )
            await session.execute(delete(User).where(User.id == user_id))
            await session.execute(
                update(PlanPrice)
                .where(PlanPrice.id == price_id)
                .values(provider_price_ids=previous_ids)
            )
            await session.commit()


# --- Plan changes --------------------------------------------------------------------------------


async def test_an_upgrade_a_downgrade_and_keeping_the_plan_follow_paddles_answers(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    user_id = await _user_id(api)
    events = recorded("starter_upgraded_downgraded_kept", user_id=user_id)
    subscription_path = "/subscriptions/sub_01ywtnw9qspet46wx0169vawmm"
    await deliver(api, db_session, *events[:3])
    assert (await _me(api))["credits"]["monthly"] == 1200

    async def change(plan: str, read_back: dict[str, Any]) -> dict[str, Any]:
        stub.answers[("GET", subscription_path)] = (200, {"data": read_back["data"]})
        response = await api.post(
            "/billing/subscription/change",
            json={"plan_price_id": await _price_id(db_session, plan)},
            headers=csrf(api),
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    # Upgrade: Paddle prorates now; the read-back applies the plan before its webhook.
    upgraded = await change("creator", events[3])
    assert upgraded["applies"] == "now"
    assert upgraded["billing"]["plan_code"] == "creator"
    assert upgraded["billing"]["credits"]["monthly"] == 3500
    await deliver(api, db_session, events[3], events[4])
    proration = await _payment(db_session, events[4]["data"]["id"])
    assert proration.kind is TransactionKind.subscription
    assert proration.amount_usd == Decimal("17.00")

    # Downgrade: Paddle switches the items at once and bills them from the renewal.
    downgraded = await change("starter", events[5])
    assert downgraded["applies"] == "at_period_end"
    assert downgraded["billing"]["plan_code"] == "creator"
    assert downgraded["billing"]["subscription"]["scheduled_plan_code"] == "starter"
    await deliver(api, db_session, events[5])
    assert (await _me(api))["plan_code"] == "creator"

    # "Keep this plan": the current price again, switched back without a charge.
    kept = await change("creator", events[6])
    assert kept["billing"]["plan_code"] == "creator"
    assert kept["billing"]["subscription"]["scheduled_plan_code"] is None
    assert stub.sent(-2) == (
        "PATCH",
        subscription_path,
        {
            "items": [{"price_id": PRICES[("creator", "month")], "quantity": 1}],
            "proration_billing_mode": "full_next_billing_period",
        },
    )
    await deliver(api, db_session, events[6])

    me = await _me(api)
    assert me["plan_code"] == "creator" and me["subscription"]["scheduled_plan_code"] is None
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200, 2300]


async def test_cancel_at_the_periods_end_and_resume_read_paddles_state_back(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    user_id = await _user_id(api)
    events = recorded("creator_yearly_canceled_resumed", user_id=user_id)
    subscription_path = "/subscriptions/sub_012ckja4casq2kn2jr4xthmxtb"
    await deliver(api, db_session, *events[:3])
    me = await _me(api)
    assert me["subscription"]["interval"] == "year" and me["credits"]["monthly"] == 3500

    stub.answers[("GET", subscription_path)] = (200, {"data": events[3]["data"]})
    canceled = await api.post("/billing/subscription/cancel", headers=csrf(api))
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["subscription"]["cancel_at_period_end"] is True
    assert stub.sent(0) == (
        "POST",
        f"{subscription_path}/cancel",
        {"effective_from": "next_billing_period"},
    )
    await deliver(api, db_session, events[3])

    stub.answers[("GET", subscription_path)] = (200, {"data": events[4]["data"]})
    resumed = await api.post("/billing/subscription/resume", headers=csrf(api))
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["subscription"]["cancel_at_period_end"] is False
    assert stub.sent(2) == ("PATCH", subscription_path, {"scheduled_change": None})

    # The rest of what Paddle sent that day: cancel and resume once more.
    await deliver(api, db_session, *events[4:])
    me = await _me(api)
    assert me["plan_code"] == "creator" and me["subscription"]["cancel_at_period_end"] is False
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [3500]


async def test_a_change_goes_through_when_paddle_cannot_be_read_back(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    events = recorded("creator_yearly_canceled_resumed", user_id=await _user_id(api))
    subscription_path = "/subscriptions/sub_012ckja4casq2kn2jr4xthmxtb"
    await deliver(api, db_session, *events[:3])
    stub.answers[("GET", subscription_path)] = (500, error("Internal server error"))

    response = await api.post("/billing/subscription/cancel", headers=csrf(api))

    # Paddle took the cancellation; its webhook brings the new state.
    assert response.status_code == 200, response.text
    assert response.json()["subscription"]["cancel_at_period_end"] is False
    assert [request.method for request in stub.requests] == ["POST", "GET"]
    await deliver(api, db_session, events[3])
    assert (await _me(api))["subscription"]["cancel_at_period_end"] is True


async def test_cancel_now_ends_the_plan_and_keeps_the_granted_credits(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user_id = await _user_id(api)
    events = recorded("creator_canceled_now", user_id=user_id)
    await deliver(api, db_session, *events[:3])
    assert (await _me(api))["plan_code"] == "creator"

    await deliver(api, db_session, *events[3:])

    me = await _me(api)
    assert me["plan_code"] == "free" and me["subscription"] is None
    assert me["credits"]["monthly"] == 3500
    stored = await db_session.scalar(
        select(Subscription).where(Subscription.user_id == uuid.UUID(user_id))
    )
    assert stored is not None and stored.status is SubscriptionStatus.canceled


async def test_the_founding_coupon_is_for_monthly_creator_and_pro_only(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    coupon = Coupon(
        code="FOUNDING30",
        percent_off=30,
        plan_codes=["creator", "pro"],
        intervals=["month"],
        provider_discount_ids={"paddle": FOUNDING_DISCOUNT},
    )
    db_session.add(coupon)
    await db_session.flush()

    for plan, interval in (("starter", "month"), ("creator", "year"), ("pro", "year")):
        refused = await _checkout(api, db_session, plan, interval, coupon_code="founding30")
        assert refused.status_code == 422, (plan, interval, refused.text)
        assert refused.json()["error"]["code"] == "coupon_invalid"
        assert refused.json()["error"]["details"]["reason"] == "not_for_item"

    started = await _checkout(api, db_session, "creator", coupon_code="founding30")
    assert started.status_code == 200, started.text
    start = started.json()
    assert start["discount_id"] == FOUNDING_DISCOUNT
    checkout = (await api.get(f"/billing/checkout/{start['session_id']}")).json()
    assert Decimal(checkout["amount_usd"]) == Decimal("20.30")
    assert checkout["coupon_code"] == "FOUNDING30"

    # Paddle's transaction carries the discount; the coupon counts once, when it completes.
    events = recorded(
        "creator_canceled_now",
        user_id=await _user_id(api),
        checkout_session_id=start["session_id"],
    )
    assert events[2]["data"]["discount_id"] == FOUNDING_DISCOUNT
    await deliver(api, db_session, *events[:3])
    for event in events[:3]:
        assert (await post(api, event)).json() == {"is_duplicate": True}

    await db_session.refresh(coupon)
    assert coupon.uses == 1
    assert (await _payment(db_session, events[2]["data"]["id"])).amount_usd == Decimal("20.30")
    assert stub.requests == []


# --- Renewals ------------------------------------------------------------------------------------


async def test_a_failed_renewal_grants_nothing_until_the_period_is_paid(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    """Paddle moves a subscription to its next period (still active) before it charges it.
    The charge failed: the user is past due without the new month's credits, and gets them
    once the card is updated in Paddle's portal and the same payment goes through."""
    user_id = await _user_id(api)
    events = recorded("starter_renewal_failed_recovered", user_id=user_id)
    await deliver(api, db_session, *events[:4])
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200]

    # The renewal: the new period first (active), then the failed charge.
    await deliver(api, db_session, events[4])
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200]
    await deliver(api, db_session, *events[5:8])

    me = await _me(api)
    assert me["plan_code"] == "starter" and me["subscription"]["status"] == "past_due"
    assert me["credits"]["monthly"] == 1200  # last month's, never this one's
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200]
    renewal = await _payment(db_session, events[5]["data"]["id"])
    assert renewal.status is TransactionStatus.failed
    assert renewal.period_start == _parse(events[4]["data"]["current_billing_period"]["starts_at"])

    # The card is updated in Paddle's portal: the same payment goes through.
    await deliver(api, db_session, *events[8:])

    me = await _me(api)
    assert me["subscription"]["status"] == "active" and me["subscription"]["grace_ends_at"] is None
    assert (await _payment(db_session, renewal.external_id)).status is TransactionStatus.completed
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200, 1200]
    assert await _deltas(db_session, user_id, CreditEntryKind.expire) == [-1200]
    assert me["credits"]["monthly"] == 1200
    for event in events:
        assert (await post(api, event)).json() == {"is_duplicate": True}
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200, 1200]


async def test_a_renewal_paid_before_its_period_moves_is_granted_when_it_moves(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    """The other order Paddle may deliver a renewal in: the payment first."""
    user_id = await _user_id(api)
    events = recorded("starter_renewal_failed_recovered", user_id=user_id)
    await deliver(api, db_session, *events[:4])
    paid = {**events[10], "event_id": "evt_m52_renewal_paid_first"}
    moved = {**events[4], "event_id": "evt_m52_renewal_moved_second"}

    await deliver(api, db_session, paid)
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200]
    await deliver(api, db_session, moved)

    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == [1200, 1200]
    me = await _me(api)
    assert me["subscription"]["status"] == "active" and me["credits"]["monthly"] == 1200


# --- Refunds -------------------------------------------------------------------------------------


async def test_a_refunded_pack_takes_back_only_bought_credits_never_given_ones(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user_id = await _user_id(api)
    owner = uuid.UUID(user_id)
    await credits.grant(db_session, owner, 250, kind=CreditEntryKind.gift)
    events = recorded("pack_1000_refunded", user_id=user_id)
    await deliver(api, db_session, events[0])
    # The user spends 900 credits: 100 of the pack's are left, beside the given ones.
    await credits.deduct(db_session, owner, 900, kind=CreditEntryKind.admin_deduct)
    given = await credits.given_lasting(db_session, owner)
    lasting = (await _me(api))["credits"]["lasting"]
    assert lasting - given == 100

    # The refund waits for Paddle's approval; nothing changes until then.
    await deliver(api, db_session, events[1])
    payment = await _payment(db_session, "txn_01pjwdpmrs36wzt5hpgwed48j6")
    assert payment.status is TransactionStatus.completed
    assert (await _me(api))["credits"]["lasting"] == lasting

    await deliver(api, db_session, events[2])

    payment = await _payment(db_session, payment.external_id)
    assert payment.status is TransactionStatus.refunded
    assert payment.refunded_usd == Decimal("12.00")
    assert await _deltas(db_session, user_id, CreditEntryKind.refund) == [-100]
    assert (await _me(api))["credits"]["lasting"] == given
    # Paddle resends the approval: nothing more is taken.
    assert (await post(api, events[2])).json() == {"is_duplicate": True}
    assert (await _me(api))["credits"]["lasting"] == given


async def test_a_partial_refund_takes_back_its_share_of_the_pack(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user_id = await _user_id(api)
    events = recorded("pack_10000_partly_refunded", user_id=user_id)
    lasting = (await _me(api))["credits"]["lasting"]
    await deliver(api, db_session, events[0])
    assert (await _me(api))["credits"]["lasting"] == lasting + 10_000

    await deliver(api, db_session, *events[1:])

    payment = await _payment(db_session, "txn_016063dggfsf7k154f49pw3c7r")
    assert payment.status is TransactionStatus.partially_refunded
    assert (payment.amount_usd, payment.refunded_usd) == (Decimal("99.00"), Decimal("49.50"))
    assert await _deltas(db_session, user_id, CreditEntryKind.refund) == [-5000]
    assert (await _me(api))["credits"]["lasting"] == lasting + 5000


# --- Subscription refunds take back the period's unused credits (M52 follow-up) -----------------

STARTER_PAYMENT = "txn_01j6c1drxvar2gvz8jp0jjrdwh"
YEARLY_PAYMENT = "txn_01sy5p3p2zs5kyn3cn0gc8sx5k"
YEARLY_SUBSCRIPTION = "sub_012ckja4casq2kn2jr4xthmxtb"


async def _starter(
    api: AsyncClient, db_session: AsyncSession
) -> tuple[uuid.UUID, list[dict[str, Any]]]:
    """Starter monthly, paid: 1,200 monthly credits. Returns the user and the recorded flow,
    whose last event is Paddle's approval of a full refund."""
    user_id = await _user_id(api)
    events = recorded("starter_declined_then_paid_then_refunded", user_id=user_id)
    await deliver(api, db_session, *events[2:5])
    assert (await _me(api))["credits"]["monthly"] == 1200
    return uuid.UUID(user_id), events


def _adjustment(
    approved: dict[str, Any],
    key: str,
    *,
    total_usd: Decimal | None = None,
    transaction_id: str | None = None,
    subscription_id: str | None = None,
) -> dict[str, Any]:
    """Another refund Paddle approved, shaped like the recorded one, with its own adjustment
    and event ids: partial for `total_usd`, otherwise full (the rest of the payment)."""
    data = {**approved["data"], "id": f"adj_m52_{key}"}
    if total_usd is not None:
        cents = str(int(total_usd * 100))
        data |= {"type": "partial", "totals": {**data["totals"], "subtotal": cents, "total": cents}}
    if transaction_id is not None:
        data["transaction_id"] = transaction_id
    if subscription_id is not None:
        data["subscription_id"] = subscription_id
    return {**approved, "event_id": f"evt_m52_{key}", "data": data}


async def _removal_notices(session: AsyncSession, user: uuid.UUID) -> tuple[int, int]:
    """The `credits_removed` notifications and emails the user got."""
    notices = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.user_id == user, Notification.event == NotificationEvent.credits_removed
        )
    )
    emails = await session.scalar(
        select(func.count())
        .select_from(EmailMessage)
        .where(EmailMessage.user_id == user, EmailMessage.kind == EmailKind.credits_removed)
    )
    return int(notices or 0), int(emails or 0)


@pytest.mark.parametrize(("spent", "removed"), [(0, 1200), (300, 900), (1200, 0)])
async def test_a_refunded_subscription_payment_takes_back_the_periods_unused_credits(
    api: AsyncClient, db_session: AsyncSession, spent: int, removed: int
) -> None:
    user, events = await _starter(api, db_session)
    await credits.deduct(db_session, user, spent, kind=CreditEntryKind.admin_deduct)
    lasting = (await _me(api))["credits"]["lasting"]

    await deliver(api, db_session, *events[5:])

    payment = await _payment(db_session, STARTER_PAYMENT)
    assert payment.status is TransactionStatus.refunded
    assert payment.refunded_usd == Decimal("12.00")
    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == (
        [-removed] if removed else []
    )
    me = await _me(api)
    assert me["credits"]["monthly"] == 0 and me["credits"]["lasting"] == lasting
    # Told only when credits were removed: one notification, one email.
    assert await _removal_notices(db_session, user) == ((1, 1) if removed else (0, 0))


async def test_a_partial_refund_takes_its_share_of_the_grant_from_the_unused_part(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user, events = await _starter(api, db_session)
    await credits.deduct(db_session, user, 300, kind=CreditEntryKind.admin_deduct)

    # Half the payment: half the period's grant (600), from the 900 unused.
    await deliver(api, db_session, _adjustment(events[-1], "half", total_usd=Decimal("6.00")))

    payment = await _payment(db_session, STARTER_PAYMENT)
    assert payment.status is TransactionStatus.partially_refunded
    assert payment.refunded_usd == Decimal("6.00")
    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == [-600]
    assert (await _me(api))["credits"]["monthly"] == 300

    # The rest: the other half (600), but only the 300 still unused.
    await deliver(api, db_session, events[-1])

    assert (await _payment(db_session, STARTER_PAYMENT)).status is TransactionStatus.refunded
    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == [-600, -300]
    assert (await _me(api))["credits"]["monthly"] == 0
    assert await _removal_notices(db_session, user) == (2, 2)


async def test_the_same_refund_delivered_twice_takes_credits_once(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user, events = await _starter(api, db_session)
    half = _adjustment(events[-1], "half", total_usd=Decimal("6.00"))
    await deliver(api, db_session, half)

    # Paddle's resend is a duplicate event; the same adjustment in another event
    # (`adjustment.created` and `.updated` can both say approved) is applied once.
    assert (await post(api, half)).json() == {"is_duplicate": True}
    await deliver(
        api,
        db_session,
        {**half, "event_id": "evt_m52_half_again", "event_type": "adjustment.created"},
    )

    payment = await _payment(db_session, STARTER_PAYMENT)
    assert payment.refunded_usd == Decimal("6.00")
    assert payment.refund_adjustment_ids == ["adj_m52_half"]
    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == [-600]
    assert (await _me(api))["credits"]["monthly"] == 600
    assert await _removal_notices(db_session, user) == (1, 1)


async def test_a_refund_leaves_the_credits_running_jobs_hold(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    """A running job holds 500 credits (it settles from the monthly bucket first): the
    refund takes only the 700 that are free, so the job's reservation stays covered."""
    user, events = await _starter(api, db_session)
    db_session.add(
        Job(
            owner_id=user,
            job_type=JobType.sample_voice,
            status=JobStatus.running,
            payload={},
            estimated_cost_usd=Decimal("2.00"),
        )
    )
    await db_session.flush()
    before = (await _me(api))["credits"]
    assert before["held"] == 500

    await deliver(api, db_session, events[-1])

    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == [-700]
    me = await _me(api)
    assert me["credits"]["monthly"] == 500 and me["credits"]["held"] == 500
    # Nothing free is left in the monthly bucket; the lasting credits are untouched.
    assert me["credits"]["lasting"] == before["lasting"]
    assert me["credits"]["available"] == before["lasting"]


async def test_a_subscription_refund_never_touches_pack_gift_or_granted_credits(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user, events = await _starter(api, db_session)
    await credits.grant(db_session, user, 250, kind=CreditEntryKind.gift)
    await credits.grant(
        db_session, user, 1000, kind=CreditEntryKind.purchase, bucket=CreditBucket.lasting
    )
    await credits.grant(db_session, user, 100, kind=CreditEntryKind.admin_grant)
    await credits.deduct(db_session, user, 300, kind=CreditEntryKind.admin_deduct)
    lasting = (await _me(api))["credits"]["lasting"]

    await deliver(api, db_session, events[-1])

    # The period's grant was 1,200: only its 900 unused go, never the lasting bucket.
    assert await _deltas(db_session, str(user), CreditEntryKind.refund) == [-900]
    me = await _me(api)
    assert me["credits"]["monthly"] == 0 and me["credits"]["lasting"] == lasting


async def test_a_refunded_yearly_payment_takes_back_only_the_months_it_covers(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    """A refund pays back the end of the year first. Half of a yearly payment covers its
    last six credit months: this month keeps its credits, those six grant none. The rest of
    the payment then covers the first six: the current one's unused credits go."""
    user_id = await _user_id(api)
    user = uuid.UUID(user_id)
    events = recorded("creator_yearly_canceled_resumed", user_id=user_id)
    await deliver(api, db_session, *events[:3])
    monthly = (await _me(api))["credits"]["monthly"]
    payment = await _payment(db_session, YEARLY_PAYMENT)
    assert payment.amount_usd == Decimal("290.00") and payment.period_start is not None
    start = payment.period_start
    template = recorded("starter_declined_then_paid_then_refunded", user_id=user_id)[-1]

    await deliver(
        api,
        db_session,
        _adjustment(
            template,
            "yearly_half",
            total_usd=Decimal("145.00"),
            transaction_id=YEARLY_PAYMENT,
            subscription_id=YEARLY_SUBSCRIPTION,
        ),
    )

    assert await _deltas(db_session, user_id, CreditEntryKind.refund) == []
    assert (await _me(api))["credits"]["monthly"] == monthly
    assert await _removal_notices(db_session, user) == (0, 0)

    subscription = await db_session.scalar(
        select(Subscription).where(Subscription.external_id == YEARLY_SUBSCRIPTION)
    )
    assert subscription is not None

    async def grant_month(month: int) -> None:
        moment = billing_service.add_months(start, month) + timedelta(hours=1)
        assert await billing_service.grant_yearly_month(db_session, subscription.id, now=moment)

    for month in range(1, 6):
        await grant_month(month)
    await credits.deduct(db_session, user, 1000, kind=CreditEntryKind.admin_deduct)

    # Month six: the rest of the payment is refunded; months one to six are covered now.
    await deliver(
        api,
        db_session,
        _adjustment(
            template,
            "yearly_rest",
            transaction_id=YEARLY_PAYMENT,
            subscription_id=YEARLY_SUBSCRIPTION,
        ),
    )

    assert (await _payment(db_session, YEARLY_PAYMENT)).status is TransactionStatus.refunded
    assert await _deltas(db_session, user_id, CreditEntryKind.refund) == [-(monthly - 1000)]
    assert (await _me(api))["credits"]["monthly"] == 0
    assert await _removal_notices(db_session, user) == (1, 1)

    # The months the first refund covered are recorded, granting nothing, once each.
    for month in range(6, 12):
        await grant_month(month)
    assert await _deltas(db_session, user_id, CreditEntryKind.grant_monthly) == (
        [0] * 6 + [monthly] * 6
    )
    assert (await _me(api))["credits"]["monthly"] == 0
    later = billing_service.add_months(start, 11) + timedelta(hours=2)
    assert not await billing_service.grant_yearly_month(db_session, subscription.id, now=later)


# --- Invoices and Paddle's refusals --------------------------------------------------------------


async def test_the_invoice_opens_paddles_pdf_for_its_owner_only(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    events = recorded("pack_1000_refunded", user_id=await _user_id(api))
    await deliver(api, db_session, events[0])
    [item] = (await api.get("/billing/transactions")).json()["items"]
    assert item["invoice_url"] == f"/billing/transactions/{item['id']}/invoice"
    pdf = "https://sandbox-invoice.paddle.com/inv_01m8956xr2.pdf?expires=3600"
    stub.answers[("GET", "/transactions/txn_01pjwdpmrs36wzt5hpgwed48j6/invoice")] = (
        200,
        {"data": {"url": pdf}},
    )

    opened = await api.get(item["invoice_url"])

    assert opened.status_code == 303 and opened.headers["location"] == pdf
    async with account_client(db_session, _settings()) as other:
        _use_stub(other, stub)
        await sign_in(other, "max@example.com")
        assert (await other.get(item["invoice_url"])).status_code == 404
        assert (await other.get(f"/billing/transactions/{uuid.uuid4()}/invoice")).status_code == (
            404
        )
    assert len(stub.requests) == 1


async def test_a_paddle_refusal_is_a_502_with_paddles_reason_and_never_the_key(
    api: AsyncClient, db_session: AsyncSession, stub: PaddleStub
) -> None:
    events = recorded("creator_canceled_now", user_id=await _user_id(api))
    await deliver(api, db_session, *events[:3])
    stub.status_code, stub.body = 400, error("customer is not active")

    response = await api.get("/billing/portal")

    assert response.status_code == 502, response.text
    body = response.json()["error"]
    assert body["code"] == "billing_provider_error"
    assert "customer is not active" in body["message"]
    assert API_KEY not in response.text
    assert stub.requests[0].url.path.endswith("/portal-sessions")


async def test_given_credits_are_counted_by_kind(db_session: AsyncSession) -> None:
    """Pure bookkeeping: gifts, the Free plan's one-time credits, and admin grants are
    given; packs and refunds are not."""
    user = User(email="m52-given@example.com", acknowledgements=[])
    db_session.add(user)
    await db_session.flush()
    for kind, amount in (
        (CreditEntryKind.gift, 250),
        (CreditEntryKind.grant_once, 100),
        (CreditEntryKind.admin_grant, 50),
        (CreditEntryKind.purchase, 1000),
    ):
        await credits.grant(db_session, user.id, amount, kind=kind, bucket=CreditBucket.lasting)

    assert await credits.given_lasting(db_session, user.id) == 400
    taken = await credits.deduct_lasting(
        db_session, user.id, 2000, kind=CreditEntryKind.refund, keep_given=True
    )
    assert taken == 1000 and user.credits_lasting == 400


def test_the_fixtures_hold_no_secret_or_personal_value() -> None:
    for path in FIXTURES.glob("*.json"):
        text = path.read_text()
        for forbidden in ("pdl_", "@", "apikey", "ntfset", "localhost"):
            assert forbidden not in text, (path.name, forbidden)
