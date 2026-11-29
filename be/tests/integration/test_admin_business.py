"""M43: the admin panel runs the business. Revenue from fixed data; a new price is a new
row (subscriptions keep theirs); every subscription action goes through the provider and
comes back as its webhook; full and partial refunds; coupons at checkout; credits granted
and deducted with an audit entry; invites, feature flags, engine switches, maintenance,
and sign-in history."""

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobStatus, JobType, SubscriptionStatus, TransactionStatus, UserRole
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.billing import BillingEvent, BillingTransaction, Coupon, PlanPrice, Subscription
from app.db.models.job import Job
from app.db.models.platform import InviteCode, SignInEvent
from app.db.models.user import User
from app.providers.object_storage import parse_list_page
from app.services import admin_operations, billing_service
from app.services.job_service import claim_next_job
from tests.accounts import account_client, account_settings, csrf, sign_in
from tests.factories import make_project

SECRET = "fake-billing-webhook-secret"  # noqa: S105 (a test value)
ADMIN = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"
MEMBER = "ada@example.com"


def _settings() -> Any:
    return account_settings(
        billing_provider="fake",
        billing_grace_days=7,
        fake_billing_webhook_secret=SecretStr(SECRET),
        admin_public_base_url=ADMIN_ORIGIN,
    )


@pytest.fixture
async def admin_user(db_session: AsyncSession) -> User:
    user = User(email=ADMIN, display_name="Root", role=UserRole.admin, acknowledgements=[])
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.fixture
async def studio(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with account_client(db_session, _settings()) as client:
        await sign_in(client, MEMBER)
        yield client


@pytest.fixture
async def admin(db_session: AsyncSession, admin_user: User) -> AsyncIterator[AsyncClient]:
    async with account_client(db_session, _settings()) as client:
        response = await client.post("/auth/admin/dev-login", json={"email": ADMIN})
        assert response.status_code == 200, response.text
        yield client


def _headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["admin_csrf"], "Origin": ADMIN_ORIGIN}


async def _member_id(studio: AsyncClient) -> uuid.UUID:
    return uuid.UUID((await studio.get("/auth/me")).json()["id"])


async def _catalog(studio: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (await studio.get("/billing/catalog")).json()
    return body


async def _price_id(studio: AsyncClient, plan: str, interval: str = "month") -> str:
    for item in (await _catalog(studio))["plans"]:
        if item["code"] == plan:
            return str(next(p["id"] for p in item["prices"] if p["interval"] == interval))
    raise AssertionError(plan)


async def _pack_id(studio: AsyncClient) -> str:
    return str((await _catalog(studio))["packs"][0]["id"])


async def _checkout(studio: AsyncClient, **body: str) -> dict[str, Any]:
    started = await studio.post("/billing/checkout", json=body, headers=csrf(studio))
    assert started.status_code == 200, started.text
    session_id = started.json()["session_id"]
    done = await studio.post(
        f"/billing/fake/sessions/{session_id}/complete",
        json={"outcome": "succeeds"},
        headers=csrf(studio),
    )
    assert done.status_code == 200, done.text
    result: dict[str, Any] = done.json()
    return result


async def _subscribe(studio: AsyncClient, plan: str = "starter") -> None:
    result = await _checkout(studio, plan_price_id=await _price_id(studio, plan))
    assert result["status"] == "completed"


async def _audit_actions(db_session: AsyncSession) -> list[str]:
    return list(await db_session.scalars(select(AdminAuditEntry.action)))


# --- A1. Revenue -----------------------------------------------------------------------------


async def test_revenue_counts_a_subscription_and_a_pack(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(studio)
    await _checkout(studio, credit_pack_id=await _pack_id(studio))
    starter = await db_session.get(PlanPrice, uuid.UUID(await _price_id(studio, "starter")))
    assert starter is not None
    pack = (await _catalog(studio))["packs"][0]

    body = (await admin.get("/admin/revenue")).json()
    assert Decimal(body["mrr_usd"]) == starter.amount_usd
    assert Decimal(body["arr_usd"]) == starter.amount_usd * 12
    assert body["active_subscriptions"] == 1 and body["paying_users"] == 1
    assert Decimal(body["pack_revenue_month_usd"]) == Decimal(pack["amount_usd"])
    assert Decimal(body["revenue_month_usd"]) == starter.amount_usd + Decimal(pack["amount_usd"])
    assert (
        next(row for row in body["by_plan"] if row["plan_code"] == "starter")[
            "active_subscriptions"
        ]
        == 1
    )


# --- A2. Catalog: a new price is a new row ---------------------------------------------------


async def test_a_new_price_is_a_new_row_and_the_subscription_keeps_its_own(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(studio)
    old_price_id = uuid.UUID(await _price_id(studio, "starter"))
    catalog = (await admin.get("/admin/catalog")).json()
    plan = next(item for item in catalog["plans"] if item["code"] == "starter")

    response = await admin.post(
        f"/admin/catalog/plans/{plan['id']}/prices",
        json={"interval": "month", "amount_usd": "13.00", "provider_price_ids": {"fake": "x"}},
        headers=_headers(admin),
    )
    assert response.status_code in (200, 201), response.text

    old = await db_session.get(PlanPrice, old_price_id, populate_existing=True)
    assert old is not None and not old.is_active
    new_id = uuid.UUID(await _price_id(studio, "starter"))
    assert new_id != old_price_id
    subscription = await billing_service.live_subscription(db_session, await _member_id(studio))
    assert subscription is not None and subscription.plan_price_id == old_price_id
    assert "price.created" in await _audit_actions(db_session)


async def test_without_an_admin_session_the_catalog_cannot_change(studio: AsyncClient) -> None:
    response = await studio.post(
        f"/admin/catalog/plans/{uuid.uuid4()}/prices",
        json={"interval": "month", "amount_usd": "1.00"},
        headers=csrf(studio),
    )
    assert response.status_code == 404


# --- A3. Subscription actions go through the provider ---------------------------------------


async def _act(admin: AsyncClient, subscription_id: uuid.UUID, **body: Any) -> None:
    response = await admin.post(
        f"/admin/subscriptions/{subscription_id}/actions", json=body, headers=_headers(admin)
    )
    assert response.status_code == 200, response.text


async def test_every_subscription_action_comes_back_as_a_provider_event(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    await _subscribe(studio)
    subscription = await billing_service.live_subscription(db_session, await _member_id(studio))
    assert subscription is not None
    events_before = await db_session.scalar(select(func.count()).select_from(BillingEvent))

    async def reload() -> Subscription:
        row = await db_session.get(Subscription, subscription.id, populate_existing=True)
        assert row is not None
        return row

    await _act(admin, subscription.id, action="cancel_at_period_end")
    assert (await reload()).cancel_at_period_end
    await _act(admin, subscription.id, action="resume")
    assert not (await reload()).cancel_at_period_end
    end = (await reload()).current_period_end
    await _act(admin, subscription.id, action="extend", days=10)
    assert (await reload()).current_period_end == end + timedelta(days=10)
    await _act(admin, subscription.id, action="pause")
    assert (await reload()).status is SubscriptionStatus.paused
    refused = await admin.post(
        f"/admin/subscriptions/{subscription.id}/actions",
        json={"action": "pause"},
        headers=_headers(admin),
    )
    assert refused.status_code == 409
    await _act(admin, subscription.id, action="unpause")
    assert (await reload()).status is SubscriptionStatus.active
    await _act(admin, subscription.id, action="cancel_now")
    assert (await reload()).status is SubscriptionStatus.canceled

    events_after = await db_session.scalar(select(func.count()).select_from(BillingEvent))
    assert (events_after or 0) >= (events_before or 0) + 6
    actions = await _audit_actions(db_session)
    for action in (
        "subscription.cancel_scheduled",
        "subscription.resumed",
        "subscription.extended",
        "subscription.paused",
        "subscription.unpaused",
        "subscription.canceled",
    ):
        assert action in actions
    detail = (await admin.get(f"/admin/subscriptions/{subscription.id}")).json()
    assert detail["status"] == "canceled" and detail["events"]


# --- A4. Refunds -----------------------------------------------------------------------------


async def _pack_transaction(db_session: AsyncSession, user_id: uuid.UUID) -> BillingTransaction:
    row = await db_session.scalar(
        select(BillingTransaction)
        .where(BillingTransaction.user_id == user_id)
        .order_by(BillingTransaction.billed_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def test_a_partial_then_a_full_refund(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    await _checkout(studio, credit_pack_id=await _pack_id(studio))
    user_id = await _member_id(studio)
    transaction = await _pack_transaction(db_session, user_id)
    amount = transaction.amount_usd

    too_much = await admin.post(
        f"/admin/transactions/{transaction.id}/refund",
        json={"amount_usd": str(amount + 1)},
        headers=_headers(admin),
    )
    assert too_much.status_code == 422

    partial = await admin.post(
        f"/admin/transactions/{transaction.id}/refund",
        json={"amount_usd": "1.00"},
        headers=_headers(admin),
    )
    assert partial.status_code == 200, partial.text
    transaction = await _pack_transaction(db_session, user_id)
    assert transaction.status is TransactionStatus.partially_refunded
    assert transaction.refunded_usd == Decimal("1.00")
    assert transaction.refund_requested_at is None

    rest = await admin.post(
        f"/admin/transactions/{transaction.id}/refund", json={}, headers=_headers(admin)
    )
    assert rest.status_code == 200, rest.text
    transaction = await _pack_transaction(db_session, user_id)
    assert transaction.status is TransactionStatus.refunded
    assert transaction.refunded_usd == amount
    again = await admin.post(
        f"/admin/transactions/{transaction.id}/refund", json={}, headers=_headers(admin)
    )
    assert again.status_code == 409
    assert (await _audit_actions(db_session)).count("transaction.refund_requested") == 2


# --- A5. Credits -----------------------------------------------------------------------------


async def test_credits_are_granted_and_deducted_with_a_reason_and_an_audit_entry(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    user_id = await _member_id(studio)
    before = (await admin.get(f"/admin/users/{user_id}/credits")).json()

    granted = await admin.post(
        f"/admin/users/{user_id}/credits/grant",
        json={"credits": 100, "reason": "beta thanks"},
        headers=_headers(admin),
    )
    assert granted.status_code == 200, granted.text
    after = (await admin.get(f"/admin/users/{user_id}/credits")).json()
    assert after["lasting"] == before["lasting"] + 100
    assert any(
        entry["note"] == "beta thanks" and entry["actor_email"] == ADMIN and entry["delta"] == 100
        for entry in after["entries"]
    )

    deducted = await admin.post(
        f"/admin/users/{user_id}/credits/deduct",
        json={"credits": 30, "reason": "test spend"},
        headers=_headers(admin),
    )
    assert deducted.status_code == 200, deducted.text
    assert (await admin.get(f"/admin/users/{user_id}/credits")).json()["lasting"] == (
        before["lasting"] + 70
    )
    too_many = await admin.post(
        f"/admin/users/{user_id}/credits/deduct",
        json={"credits": 10_000_000, "reason": "too much"},
        headers=_headers(admin),
    )
    assert too_many.status_code == 409
    actions = await _audit_actions(db_session)
    assert "credits.granted" in actions and "credits.deducted" in actions

    check = await admin.post("/admin/credits/check", headers=_headers(admin))
    assert check.status_code == 200 and check.json()["drift"] == []


# --- A6. Coupons -----------------------------------------------------------------------------


async def test_a_coupon_discounts_the_checkout_and_counts_its_use(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    created = await admin.post(
        "/admin/coupons",
        json={"code": "beta50", "percent_off": 50, "plan_codes": ["starter"], "max_uses": 1},
        headers=_headers(admin),
    )
    assert created.status_code in (200, 201), created.text
    price = await db_session.get(PlanPrice, uuid.UUID(await _price_id(studio, "starter")))
    assert price is not None

    unknown = await studio.post(
        "/billing/checkout",
        json={"plan_price_id": str(price.id), "coupon_code": "NOPE"},
        headers=csrf(studio),
    )
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "coupon_invalid"
    wrong_item = await studio.post(
        "/billing/checkout",
        json={"credit_pack_id": await _pack_id(studio), "coupon_code": "BETA50"},
        headers=csrf(studio),
    )
    assert wrong_item.status_code == 422
    assert wrong_item.json()["error"]["details"]["reason"] == "not_for_item"

    result = await _checkout(studio, plan_price_id=str(price.id), coupon_code="beta50")
    assert result["status"] == "completed"
    assert Decimal(result["amount_usd"]) == (price.amount_usd / 2).quantize(Decimal("0.01"))
    assert result["coupon_code"] == "BETA50"
    coupon = await db_session.scalar(
        select(Coupon).where(Coupon.code == "BETA50").execution_options(populate_existing=True)
    )
    assert coupon is not None and coupon.uses == 1
    transaction = await _pack_transaction(db_session, await _member_id(studio))
    assert transaction.amount_usd == (price.amount_usd / 2).quantize(Decimal("0.01"))

    used = await admin.delete(f"/admin/coupons/{coupon.id}", headers=_headers(admin))
    assert used.status_code == 409


# --- C5. Invites -----------------------------------------------------------------------------


async def test_an_invite_lets_one_new_email_in_once(
    admin: AsyncClient, db_session: AsyncSession
) -> None:
    created = await admin.post(
        "/admin/invites", json={"count": 1, "note": "friends"}, headers=_headers(admin)
    )
    assert created.status_code == 201, created.text
    code = created.json()[0]["code"]

    async with account_client(db_session, _settings()) as guest:
        refused = await guest.post("/auth/dev-login", json={"email": "new@example.com"})
        assert refused.status_code == 403
        allowed = await guest.post(
            "/auth/dev-login", json={"email": "new@example.com", "invite": code.lower()}
        )
        assert allowed.status_code == 200, allowed.text
    async with account_client(db_session, _settings()) as other:
        again = await other.post(
            "/auth/dev-login", json={"email": "other@example.com", "invite": code}
        )
        assert again.status_code == 403
        assert again.json()["error"]["details"]["reason"] == "invite_invalid"

    invite = await db_session.scalar(
        select(InviteCode).where(InviteCode.code == code).execution_options(populate_existing=True)
    )
    assert invite is not None and invite.used_email == "new@example.com"
    deleted = await admin.delete(f"/admin/invites/{invite.id}", headers=_headers(admin))
    assert deleted.status_code == 409


# --- C1, C2, C4. Flags, engines, maintenance -------------------------------------------------


async def test_a_flag_turns_a_feature_off_and_a_user_override_wins(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    assert "dubbing" not in (await studio.get("/features")).json()["disabled"]
    off = await admin.put(
        "/admin/flags/dubbing",
        json={"is_enabled": False, "plan_overrides": {}, "user_overrides": []},
        headers=_headers(admin),
    )
    assert off.status_code == 200, off.text
    assert "dubbing" in (await studio.get("/features")).json()["disabled"]

    override = await admin.put(
        "/admin/flags/dubbing",
        json={
            "is_enabled": False,
            "plan_overrides": {"free": False},
            "user_overrides": [{"email": MEMBER, "is_enabled": True}],
        },
        headers=_headers(admin),
    )
    assert override.status_code == 200, override.text
    assert "dubbing" not in (await studio.get("/features")).json()["disabled"]

    unknown = await admin.put(
        "/admin/flags/dubbing",
        json={
            "is_enabled": True,
            "user_overrides": [{"email": "nobody@example.com", "is_enabled": True}],
        },
        headers=_headers(admin),
    )
    assert unknown.status_code == 422
    assert "flag.updated" in await _audit_actions(db_session)


async def test_the_sign_in_card_reads_the_apple_and_email_flags(
    admin: AsyncClient, studio: AsyncClient
) -> None:
    before = (await studio.get("/auth/config")).json()
    off = await admin.put(
        "/admin/flags/apple_sign_in",
        json={"is_enabled": False, "plan_overrides": {}, "user_overrides": []},
        headers=_headers(admin),
    )
    after = (await studio.get("/auth/config")).json()

    assert off.status_code == 200, off.text
    assert before["is_apple_sign_in_shown"] is True
    assert after["is_apple_sign_in_shown"] is False
    assert after["is_email_sign_in_shown"] is True


async def test_an_engine_is_paused_with_a_reason(
    admin: AsyncClient, studio: AsyncClient, db_session: AsyncSession
) -> None:
    no_reason = await admin.put(
        "/admin/engines/runpod", json={"is_enabled": False}, headers=_headers(admin)
    )
    assert no_reason.status_code == 422
    paused = await admin.put(
        "/admin/engines/runpod",
        json={"is_enabled": False, "reason": "GPU outage"},
        headers=_headers(admin),
    )
    assert paused.status_code == 200, paused.text
    status = (await studio.get("/status")).json()
    assert status["paused_engines"] == [{"engine": "runpod", "reason": "GPU outage"}]
    back = await admin.put(
        "/admin/engines/runpod", json={"is_enabled": True}, headers=_headers(admin)
    )
    assert back.status_code == 200
    assert (await studio.get("/status")).json()["paused_engines"] == []
    actions = await _audit_actions(db_session)
    assert "engine.disabled" in actions and "engine.enabled" in actions


async def test_maintenance_refuses_changes_but_not_reads(
    admin: AsyncClient, studio: AsyncClient
) -> None:
    on = await admin.put(
        "/admin/maintenance",
        json={"is_on": True, "message": {"en": "Back at 6", "az": "Saat 6-da"}},
        headers=_headers(admin),
    )
    assert on.status_code == 200, on.text
    assert (await studio.get("/status")).json()["maintenance"]["is_on"] is True
    assert (await studio.get("/projects")).status_code == 200
    refused = await studio.post(
        "/projects", json={"title": "x", "topic": "y"}, headers=csrf(studio)
    )
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "maintenance"
    assert "Retry-After" in refused.headers

    off = await admin.put("/admin/maintenance", json={"is_on": False}, headers=_headers(admin))
    assert off.status_code == 200
    assert (await studio.get("/status")).json()["maintenance"]["is_on"] is False


# --- B1. Profile, sign-in history ------------------------------------------------------------


async def test_sign_ins_are_recorded_with_the_country_and_shown_on_the_profile(
    admin: AsyncClient, db_session: AsyncSession
) -> None:
    async with account_client(db_session, _settings()) as client:
        response = await client.post(
            "/auth/dev-login",
            json={"email": MEMBER},
            headers={"CF-IPCountry": "AZ", "User-Agent": "test-agent"},
        )
        assert response.status_code == 200
        user_id = uuid.UUID(response.json()["id"])
    event = await db_session.scalar(select(SignInEvent).where(SignInEvent.user_id == user_id))
    assert event is not None and event.country == "AZ" and event.method == "development"

    profile = (await admin.get(f"/admin/users/{user_id}/profile")).json()
    assert profile["sign_ins"][0]["country"] == "AZ"
    assert profile["plan_code"] == "free"

    tags = await admin.put(
        f"/admin/users/{user_id}/tags", json={"tags": ["Beta", "beta"]}, headers=_headers(admin)
    )
    assert tags.status_code == 200 and tags.json()["tags"] == ["beta"]
    bad = await admin.put(
        f"/admin/users/{user_id}/tags", json={"tags": ["no spaces"]}, headers=_headers(admin)
    )
    assert bad.status_code == 422
    note = await admin.post(
        f"/admin/users/{user_id}/notes",
        json={"body": "Asked for more credits"},
        headers=_headers(admin),
    )
    assert note.status_code == 201 and note.json()["notes"][0]["author_email"] == ADMIN
    work = await admin.get(f"/admin/users/{user_id}/work")
    assert work.status_code == 200
    assert "user.work_viewed" in await _audit_actions(db_session)


# --- Pure helpers ----------------------------------------------------------------------------


def test_a_list_page_is_parsed_without_an_xml_parser() -> None:
    body = (
        "<ListBucketResult><KeyCount>2</KeyCount><IsTruncated>true</IsTruncated>"
        "<NextContinuationToken>abc&amp;d</NextContinuationToken></ListBucketResult>"
    )
    assert parse_list_page(body) == (2, "abc&d")
    last = (
        "<ListBucketResult><KeyCount>0</KeyCount>"
        "<IsTruncated>false</IsTruncated></ListBucketResult>"
    )
    assert parse_list_page(last) == (0, None)


def test_invite_codes_have_no_look_alikes() -> None:
    codes = {admin_operations.new_invite_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(len(code) == 10 and not set(code) & set("01OI") for code in codes)


async def test_a_paused_engine_keeps_its_queued_jobs_waiting(
    db_session: AsyncSession, admin_user: User
) -> None:
    project = make_project()
    project.owner_id = admin_user.id
    db_session.add(project)
    await db_session.flush()
    clip = Job(
        job_type=JobType.generate_clip,
        status=JobStatus.queued,
        owner_id=admin_user.id,
        project_id=project.id,
        payload={"platform_engine": True},
    )
    render = Job(
        job_type=JobType.render_video,
        status=JobStatus.queued,
        owner_id=admin_user.id,
        project_id=project.id,
        payload={},
    )
    db_session.add_all([clip, render])
    await db_session.flush()

    first = await claim_next_job(db_session, paused_groups=["runpod"])
    assert first is not None and first.id == render.id
    assert await claim_next_job(db_session, paused_groups=["runpod"]) is None
    resumed = await claim_next_job(db_session)
    assert resumed is not None and resumed.id == clip.id
