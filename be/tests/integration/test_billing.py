"""M42: plans and credits end to end with the fake payment provider. Every change comes
back as a signed webhook in Paddle's format through the same handler as Paddle's: a
checkout grants the plan's monthly credits, a pack its lasting credits, a replayed event
changes nothing, an upgrade applies now and a downgrade at the renewal, a failed renewal
keeps the plan through the grace period, and a bad or stale signature is refused."""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import BillingInterval, SubscriptionStatus
from app.db.models.billing import BillingEvent, Plan, Subscription
from app.db.models.user import User
from app.providers.billing import SIGNATURE_HEADER, FakeBillingProvider, event_body, sign
from app.services import billing_service, render_service
from tests.accounts import account_client, account_settings, csrf, sign_in

SECRET = "fake-billing-webhook-secret"  # noqa: S105 (a test value)
GRACE_DAYS = 7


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


async def _me(api: AsyncClient) -> dict[str, Any]:
    response = await api.get("/billing/me")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def _catalog(api: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (await api.get("/billing/catalog")).json()
    return body


async def _price_id(api: AsyncClient, plan: str, interval: str = "month") -> str:
    for item in (await _catalog(api))["plans"]:
        if item["code"] == plan:
            return str(next(p["id"] for p in item["prices"] if p["interval"] == interval))
    raise AssertionError(plan)


async def _pack_id(api: AsyncClient, code: str = "credits_1000") -> str:
    return str(next(p["id"] for p in (await _catalog(api))["packs"] if p["code"] == code))


async def _checkout(api: AsyncClient, outcome: str = "succeeds", **body: str) -> dict[str, Any]:
    started = await api.post("/billing/checkout", json=body, headers=csrf(api))
    assert started.status_code == 200, started.text
    start = started.json()
    assert start["kind"] == "redirect"
    # M46: the fake checkout page is in the studio, under /app.
    assert start["url"] == f"http://app.test/app/billing/checkout/{start['session_id']}"
    done = await api.post(
        f"/billing/fake/sessions/{start['session_id']}/complete",
        json={"outcome": outcome},
        headers=csrf(api),
    )
    assert done.status_code == 200, done.text
    result: dict[str, Any] = done.json()
    return result


async def _subscribe(api: AsyncClient, plan: str = "starter") -> None:
    assert (await _checkout(api, plan_price_id=await _price_id(api, plan)))["status"] == (
        "completed"
    )


async def _subscription(db_session: AsyncSession, api: AsyncClient) -> Subscription:
    user_id = uuid.UUID((await _me_auth(api))["id"])
    subscription = await billing_service.live_subscription(db_session, user_id)
    assert subscription is not None
    return subscription


async def _me_auth(api: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (await api.get("/auth/me")).json()
    return body


# --- Sign-up, plans, packs -----------------------------------------------------------------------


async def test_a_new_user_starts_on_free_with_its_one_time_credits(api: AsyncClient) -> None:
    me = await _me(api)

    assert me["plan_code"] == "free" and me["subscription"] is None
    assert me["credits"] == {
        "monthly": 0,
        "lasting": 250,
        "held": 0,
        "available": 250,
        "is_unlimited": False,
    }
    assert me["entitlements"]["max_render_resolution"] == "720p"
    assert me["entitlements"]["end_card"] is True
    history = (await api.get("/billing/credits")).json()["items"]
    assert [(item["kind"], item["delta"]) for item in history] == [("grant_once", 250)]


async def test_the_catalog_shows_customer_prices_and_the_credit_factor(api: AsyncClient) -> None:
    catalog = await _catalog(api)

    assert catalog["provider"] == "fake"
    assert [plan["code"] for plan in catalog["plans"]] == ["free", "starter", "creator", "pro"]
    assert {pack["code"]: pack["credits"] for pack in catalog["packs"]} == {
        "credits_1000": 1000,
        "credits_3000": 3000,
    }
    assert all(price["is_available"] for plan in catalog["plans"] for price in plan["prices"])


async def test_checkout_of_a_plan_grants_its_monthly_credits(api: AsyncClient) -> None:
    await _subscribe(api, "starter")

    me = await _me(api)
    assert me["plan_code"] == "starter"
    assert me["subscription"]["status"] == "active"
    assert me["subscription"]["interval"] == "month"
    assert (me["credits"]["monthly"], me["credits"]["lasting"]) == (1200, 250)
    assert me["entitlements"]["max_render_resolution"] == "1080p"
    assert me["entitlements"]["end_card"] is False
    transactions = (await api.get("/billing/transactions")).json()["items"]
    assert [(t["kind"], t["status"], t["plan_code"]) for t in transactions] == [
        ("subscription", "completed", "starter")
    ]


async def test_a_second_plan_checkout_is_refused(api: AsyncClient) -> None:
    await _subscribe(api, "starter")

    response = await api.post(
        "/billing/checkout",
        json={"plan_price_id": await _price_id(api, "creator")},
        headers=csrf(api),
    )

    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "has_subscription"


async def test_a_credit_pack_adds_lasting_credits(api: AsyncClient) -> None:
    checkout = await _checkout(api, credit_pack_id=await _pack_id(api))

    assert checkout["status"] == "completed" and checkout["credits"] == 1000
    me = await _me(api)
    assert (me["plan_code"], me["credits"]["lasting"]) == ("free", 1250)


async def test_a_declined_payment_grants_nothing(api: AsyncClient) -> None:
    checkout = await _checkout(api, "declined", credit_pack_id=await _pack_id(api))

    assert checkout["status"] == "failed"
    assert (await _me(api))["credits"]["lasting"] == 250
    again = await api.post(
        f"/billing/fake/sessions/{checkout['id']}/complete",
        json={"outcome": "succeeds"},
        headers=csrf(api),
    )
    assert again.status_code == 409


async def test_a_refunded_pack_takes_its_credits_back(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await _checkout(api, credit_pack_id=await _pack_id(api))
    user_id = uuid.UUID((await _me_auth(api))["id"])
    transaction = (await billing_service.transactions_of(db_session, user_id))[0]
    fake = _fake()

    await billing_service.deliver(
        db_session,
        fake,
        await fake.refund(transaction.external_id),
        grace_days=GRACE_DAYS,
    )

    assert (await _me(api))["credits"]["lasting"] == 250


# --- Webhooks ------------------------------------------------------------------------------------


async def _pack_webhook(
    api: AsyncClient, *, now: datetime | None = None
) -> tuple[dict[str, str], bytes]:
    """A signed `transaction.completed` for a pack checkout opened (not completed) now."""
    started = await api.post(
        "/billing/checkout", json={"credit_pack_id": await _pack_id(api)}, headers=csrf(api)
    )
    user_id = (await _me_auth(api))["id"]
    moment = now or datetime.now(UTC)
    data = _fake().transaction_data(
        transaction_id=f"txn_{uuid.uuid4().hex[:20]}",
        status="completed",
        customer_id="ctm_test_customer",
        price_external_id="fake_pack_credits_1000",
        amount_usd=Decimal("12.00"),
        custom_data={"checkout_session_id": started.json()["session_id"], "user_id": user_id},
        subscription_id=None,
        now=moment,
    )
    body = event_body("transaction.completed", data, occurred_at=moment)
    headers = {SIGNATURE_HEADER: sign(SECRET, body, int(moment.timestamp()))}
    return headers, body


async def test_a_signed_webhook_is_applied_once_and_a_replay_is_a_no_op(api: AsyncClient) -> None:
    headers, body = await _pack_webhook(api)

    first = await api.post("/billing/webhooks/fake", content=body, headers=headers)
    replay = await api.post("/billing/webhooks/fake", content=body, headers=headers)

    assert first.status_code == 200 and first.json() == {"is_duplicate": False}
    assert replay.status_code == 200 and replay.json() == {"is_duplicate": True}
    assert (await _me(api))["credits"]["lasting"] == 1250


async def test_a_wrong_signature_is_refused(api: AsyncClient) -> None:
    headers, body = await _pack_webhook(api)
    tampered = body.replace(b"12.00", b"99.00") if b"12.00" in body else body + b" "

    for sent_headers, sent_body in (
        (headers, tampered),
        (
            {SIGNATURE_HEADER: sign("another-secret", body, int(datetime.now(UTC).timestamp()))},
            body,
        ),
        ({}, body),
        ({SIGNATURE_HEADER: "nonsense"}, body),
    ):
        response = await api.post("/billing/webhooks/fake", content=sent_body, headers=sent_headers)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "bad_signature"
    assert (await _me(api))["credits"]["lasting"] == 250


async def test_a_stale_signature_is_refused(api: AsyncClient) -> None:
    headers, body = await _pack_webhook(api, now=datetime.now(UTC) - timedelta(minutes=10))

    response = await api.post("/billing/webhooks/fake", content=body, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["details"]["reason"] == "bad_signature"


async def test_webhooks_of_another_provider_are_not_found(api: AsyncClient) -> None:
    headers, body = await _pack_webhook(api)

    response = await api.post("/billing/webhooks/paddle", content=body, headers=headers)

    assert response.status_code == 404


async def test_an_event_that_does_not_apply_is_stored_with_its_error(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    moment = datetime.now(UTC)
    body = event_body(
        "subscription.created",
        {
            "id": "sub_unknown",
            "status": "active",
            "items": [{"price": {"id": "price_nobody_has"}}],
        },
        occurred_at=moment,
    )
    headers = {SIGNATURE_HEADER: sign(SECRET, body, int(moment.timestamp()))}

    response = await api.post("/billing/webhooks/fake", content=body, headers=headers)

    # Acknowledged (so the provider stops retrying), recorded with what went wrong.
    assert response.status_code == 200
    event_id = json.loads(body)["event_id"]
    stored = await db_session.scalar(select(BillingEvent).where(BillingEvent.event_id == event_id))
    assert stored is not None and stored.error_message


# --- Plan changes and renewals -------------------------------------------------------------------


async def test_an_upgrade_applies_now_with_the_difference_in_credits(api: AsyncClient) -> None:
    await _subscribe(api, "starter")

    response = await api.post(
        "/billing/subscription/change",
        json={"plan_price_id": await _price_id(api, "creator")},
        headers=csrf(api),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applies"] == "now" and body["billing"]["plan_code"] == "creator"
    assert body["billing"]["credits"]["monthly"] == 3500


async def test_a_downgrade_waits_for_the_renewal(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(api, "creator")

    response = await api.post(
        "/billing/subscription/change",
        json={"plan_price_id": await _price_id(api, "starter")},
        headers=csrf(api),
    )

    assert response.status_code == 200 and response.json()["applies"] == "at_period_end"
    me = await _me(api)
    assert me["plan_code"] == "creator" and me["subscription"]["scheduled_plan_code"] == "starter"
    subscription = await _subscription(db_session, api)
    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )
    me = await _me(api)
    # The monthly credits left expired; the new plan's were granted for the new period.
    assert me["plan_code"] == "starter" and me["subscription"]["scheduled_plan_code"] is None
    assert me["credits"]["monthly"] == 1200 and me["credits"]["lasting"] == 250


async def test_a_renewal_grants_a_new_period_once(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(api, "starter")
    subscription = await _subscription(db_session, api)
    first_end = subscription.current_period_end

    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )

    assert subscription.current_period_start >= first_end
    history = (await api.get("/billing/credits")).json()["items"]
    grants = [item["delta"] for item in history if item["kind"] == "grant_monthly"]
    assert grants == [1200, 1200]
    assert (await _me(api))["credits"]["monthly"] == 1200


async def test_a_failed_renewal_keeps_the_plan_through_the_grace_period(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(api, "starter")
    subscription = await _subscription(db_session, api)

    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "fails", grace_days=GRACE_DAYS
    )

    assert subscription.status is SubscriptionStatus.past_due
    me = await _me(api)
    assert me["plan_code"] == "starter" and me["subscription"]["grace_ends_at"] is not None
    # Within the grace period nothing changes; after it the user is on Free.
    now = datetime.now(UTC)
    assert (
        await billing_service.demote_expired_grace(
            db_session, now=now + timedelta(days=GRACE_DAYS - 1), grace_days=GRACE_DAYS
        )
        == 0
    )
    demoted = await billing_service.demote_expired_grace(
        db_session, now=now + timedelta(days=GRACE_DAYS + 1), grace_days=GRACE_DAYS
    )
    assert demoted == 1
    user = await db_session.get(User, subscription.user_id)
    assert user is not None and user.plan_id is None
    # A later successful payment brings the plan back.
    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )
    assert (await _me(api))["plan_code"] == "starter"


async def test_cancel_resume_and_the_end_of_a_cancelled_plan(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(api, "starter")

    cancelled = (await api.post("/billing/subscription/cancel", headers=csrf(api))).json()
    assert cancelled["subscription"]["cancel_at_period_end"] is True
    assert cancelled["plan_code"] == "starter"
    resumed = (await api.post("/billing/subscription/resume", headers=csrf(api))).json()
    assert resumed["subscription"]["cancel_at_period_end"] is False

    await api.post("/billing/subscription/cancel", headers=csrf(api))
    subscription = await _subscription(db_session, api)
    await billing_service.renew_fake(
        db_session, _fake(), subscription.id, "succeeds", grace_days=GRACE_DAYS
    )

    assert subscription.status is SubscriptionStatus.canceled
    me = await _me(api)
    assert me["plan_code"] == "free" and me["subscription"] is None


async def test_without_a_plan_there_is_nothing_to_change(api: AsyncClient) -> None:
    response = await api.post("/billing/subscription/cancel", headers=csrf(api))

    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "no_subscription"


async def test_a_yearly_plan_has_a_year_long_period(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    assert (await _checkout(api, plan_price_id=await _price_id(api, "pro", "year")))[
        "status"
    ] == "completed"

    subscription = await _subscription(db_session, api)
    assert (subscription.current_period_end - subscription.current_period_start).days == 365
    me = await _me(api)
    assert me["subscription"]["interval"] == BillingInterval.year.value
    assert me["entitlements"]["priority"] == 1


async def test_the_plan_caps_the_render_size(api: AsyncClient, db_session: AsyncSession) -> None:
    user_id = uuid.UUID((await _me_auth(api))["id"])

    assert await render_service.max_render_resolution(db_session, user_id) == "720p"
    await _subscribe(api, "starter")
    assert await render_service.max_render_resolution(db_session, user_id) == "1080p"


async def test_the_public_catalog_is_read_signed_out_and_matches_the_studio_s(
    db_session: AsyncSession, api: AsyncClient
) -> None:
    """M44: the landing and the pricing page read the catalog without a session."""
    settings = account_settings(billing_provider="fake")
    async with account_client(db_session, settings) as visitor:
        signed_out = await visitor.get("/public/catalog")
        assert (await visitor.get("/billing/catalog")).status_code == 401
    assert signed_out.status_code == 200
    assert signed_out.json() == await _catalog(api)

    plans = {plan.code: plan for plan in await db_session.scalars(select(Plan))}
    plans["pro"].is_public = False
    plans["creator"].archived_at = datetime.now(UTC)
    await db_session.flush()
    async with account_client(db_session, settings) as visitor:
        codes = [plan["code"] for plan in (await visitor.get("/public/catalog")).json()["plans"]]
    assert codes == ["free", "starter"]
