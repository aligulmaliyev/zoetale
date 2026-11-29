"""M42 C7: Paddle over HTTP, against a stub: the Bearer key only in the header, the right
paths and bodies, one request each (never retried), errors without the key, and the
webhook signature (`Paddle-Signature: ts=…;h1=…`, HMAC-SHA256 of "ts:body")."""

import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import Settings
from app.errors import BillingProviderError
from app.providers.billing import (
    SIGNATURE_HEADER,
    CheckoutRequest,
    FakeBillingProvider,
    SubscriptionState,
    WebhookSignatureError,
    sign,
    verify_signature,
)
from app.providers.factory import create_billing_provider
from app.providers.paddle_billing import (
    LIVE_BASE_URL,
    SANDBOX_BASE_URL,
    PaddleBillingProvider,
    PaddleError,
)
from tests.fakes.paddle_http import PaddleStub, error, portal_session

API_KEY = "pdl_sdbx_apikey_0123456789abcdef"
SECRET = "pdl_ntfset_01_secret"  # noqa: S105 (a test value)
CLIENT_TOKEN = "test_client_token"  # noqa: S105 (a test value)
NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def _paddle(stub: PaddleStub, environment: str = "sandbox") -> PaddleBillingProvider:
    return PaddleBillingProvider(
        api_key=API_KEY,
        webhook_secret=SECRET,
        client_token=CLIENT_TOKEN,
        environment=environment,
        app_base_url="https://zoetale.test",
        transport=stub.transport,
    )


def _state() -> SubscriptionState:
    return SubscriptionState(
        external_id="sub_01",
        status="active",
        customer_external_id="ctm_01",
        price_external_id="pri_starter_month",
        period_start=NOW,
        period_end=NOW + timedelta(days=30),
        cancel_at_period_end=False,
        custom_data={},
    )


def test_the_signature_is_hmac_sha256_of_timestamp_colon_body() -> None:
    body = b'{"event_id":"evt_01","event_type":"transaction.completed"}'
    timestamp = 1_700_000_000
    expected = hmac.new(SECRET.encode(), b"1700000000:" + body, hashlib.sha256).hexdigest()

    assert sign(SECRET, body, timestamp) == f"ts={timestamp};h1={expected}"
    moment = datetime.fromtimestamp(timestamp, UTC)
    verify_signature(SECRET, {SIGNATURE_HEADER: f"ts={timestamp};h1={expected}"}, body, now=moment)
    # Several h1 values (Paddle sends two while a secret rotates): one match is enough.
    verify_signature(
        SECRET,
        {"paddle-signature": f"ts={timestamp};h1=deadbeef;h1={expected}"},
        body,
        now=moment,
    )


@pytest.mark.parametrize(
    ("header", "shift_seconds"),
    [
        (None, 0),
        ("ts=abc;h1=00", 0),
        ("h1=00", 0),
        ("ts=1700000000", 0),
        ("ts=1700000000;h1=00", 0),
        ("valid", 301),
        ("valid", -301),
    ],
)
def test_a_bad_signature_is_refused(header: str | None, shift_seconds: int) -> None:
    body = b'{"event_id":"evt_01"}'
    timestamp = 1_700_000_000
    value = sign(SECRET, body, timestamp) if header == "valid" else header
    headers = {SIGNATURE_HEADER: value} if value is not None else {}
    moment = datetime.fromtimestamp(timestamp + shift_seconds, UTC)

    with pytest.raises(WebhookSignatureError):
        verify_signature(SECRET, headers, body, now=moment)


def test_a_signature_within_five_minutes_is_accepted() -> None:
    body = b'{"event_id":"evt_01"}'
    header = sign(SECRET, body, 1_700_000_000)

    verify_signature(
        SECRET,
        {SIGNATURE_HEADER: header},
        body,
        now=datetime.fromtimestamp(1_700_000_000 + 300, UTC),
    )


def test_the_environment_picks_the_api() -> None:
    assert _paddle(PaddleStub()).base_url == SANDBOX_BASE_URL
    assert _paddle(PaddleStub(), "production").base_url == LIVE_BASE_URL


async def test_an_upgrade_prorates_now_and_a_downgrade_bills_next_period() -> None:
    stub = PaddleStub()
    paddle = _paddle(stub)

    assert await paddle.change_plan(_state(), "pri_creator_month", immediately=True) == []
    await paddle.change_plan(_state(), "pri_starter_month", immediately=False)

    assert stub.sent(0) == (
        "PATCH",
        "/subscriptions/sub_01",
        {
            "items": [{"price_id": "pri_creator_month", "quantity": 1}],
            "proration_billing_mode": "prorated_immediately",
        },
    )
    assert stub.sent(1)[2] == {
        "items": [{"price_id": "pri_starter_month", "quantity": 1}],
        "proration_billing_mode": "full_next_billing_period",
    }
    for request in stub.requests:
        assert request.headers["authorization"] == f"Bearer {API_KEY}"
        assert API_KEY not in str(request.url) and API_KEY.encode() not in request.content


async def test_cancel_resume_portal_and_refund() -> None:
    stub = PaddleStub(body=portal_session("https://customer-portal.paddle.com/cpl_01"))
    paddle = _paddle(stub)

    await paddle.cancel(_state())
    await paddle.resume(_state())
    url = await paddle.portal_url("ctm_01")
    await paddle.refund("txn_01")

    assert stub.sent(0) == (
        "POST",
        "/subscriptions/sub_01/cancel",
        {"effective_from": "next_billing_period"},
    )
    assert stub.sent(1) == ("PATCH", "/subscriptions/sub_01", {"scheduled_change": None})
    assert stub.sent(2)[:2] == ("POST", "/customers/ctm_01/portal-sessions")
    assert url == "https://customer-portal.paddle.com/cpl_01"
    method, path, body = stub.sent(3)
    assert (method, path) == ("POST", "/adjustments")
    assert body is not None and body["action"] == "refund" and body["transaction_id"] == "txn_01"


async def test_a_refusal_names_paddles_reason_and_never_the_key() -> None:
    stub = PaddleStub(status_code=400, body=error("price_id is not valid"))

    with pytest.raises(PaddleError) as refused:
        await _paddle(stub).cancel(_state())

    assert "400" in str(refused.value) and "price_id is not valid" in str(refused.value)
    assert API_KEY not in str(refused.value)


async def test_the_subscription_and_the_invoice_are_read_from_paddle() -> None:
    """M52: the state after a change, and a fresh invoice link (Paddle's lasts an hour)."""
    stub = PaddleStub(
        answers={
            ("GET", "/subscriptions/sub_01"): (200, {"data": {"id": "sub_01", "status": "active"}}),
            ("GET", "/transactions/txn_01/invoice"): (
                200,
                {"data": {"url": "https://sandbox-invoice.paddle.com/inv_01.pdf"}},
            ),
            ("GET", "/transactions/txn_02/invoice"): (200, {"data": {"url": None}}),
        }
    )
    paddle = _paddle(stub)

    assert await paddle.subscription_snapshot("sub_01") == {"id": "sub_01", "status": "active"}
    assert await paddle.invoice_url("txn_01") == "https://sandbox-invoice.paddle.com/inv_01.pdf"
    assert await paddle.invoice_url("txn_02") is None
    assert [request.method for request in stub.requests] == ["GET", "GET", "GET"]
    assert (
        await FakeBillingProvider(
            webhook_secret=SECRET, app_base_url="http://app.test"
        ).invoice_url("txn_01")
        is None
    )


def test_a_paddle_error_answers_502_billing_provider_error() -> None:
    """M52: a route that meets Paddle's refusal answers it, not a 500."""
    refused = PaddleError("Paddle refused the request (400): customer is not active")

    assert isinstance(refused, BillingProviderError)
    assert refused.status_code == 502 and refused.code == "billing_provider_error"


async def test_a_request_is_sent_once_even_when_paddle_cannot_be_reached() -> None:
    stub = PaddleStub(fail_with=httpx.ReadTimeout)

    with pytest.raises(PaddleError, match="could not be reached"):
        await _paddle(stub).cancel(_state())

    assert len(stub.requests) == 1


async def test_the_checkout_is_paddles_overlay_with_our_session() -> None:
    session_id, user_id = uuid.uuid4(), uuid.uuid4()
    start = await _paddle(PaddleStub()).start_checkout(
        CheckoutRequest(
            session_id=session_id,
            user_id=user_id,
            price_external_id="pri_starter_month",
            customer_external_id=None,
            email="ada@example.com",
        )
    )

    assert start.kind == "paddle_overlay" and start.price_id == "pri_starter_month"
    assert start.client_token == CLIENT_TOKEN and start.environment == "sandbox"
    assert start.custom_data == {"checkout_session_id": str(session_id), "user_id": str(user_id)}
    # M46: Paddle sends the browser back to the studio's checkout page under /app.
    assert start.url == f"https://zoetale.test/app/billing/checkout/{session_id}"


def test_the_factory_builds_the_configured_provider() -> None:
    assert isinstance(
        create_billing_provider(Settings(billing_provider="fake")), FakeBillingProvider
    )
    paddle = create_billing_provider(
        Settings(
            billing_provider="paddle",
            paddle_client_token=CLIENT_TOKEN,
            paddle_environment="sandbox",
        )
    )
    assert isinstance(paddle, PaddleBillingProvider) and paddle.base_url == SANDBOX_BASE_URL
