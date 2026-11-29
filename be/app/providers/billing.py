"""M42: who takes the money (CLAUDE.md §5 "Plans and credits").

`BillingProvider` is the one interface; `create_billing_provider` (in `factory.py`) the
only place one is built. Both providers speak Paddle's webhook format (event names and
`data` shapes), so one processor (`services/billing_service.py`) handles both:

- **Paddle** (`paddle_billing.py`): the checkout is Paddle.js's overlay; Paddle sends
  signed webhooks.
- **Fake** (development and tests): its checkout page completes a session in the studio;
  every change it makes comes back as webhooks signed with `FAKE_BILLING_WEBHOOK_SECRET`
  in Paddle's format, handed to the same webhook path in process.

Signatures (Paddle docs, verified 2026-11-21): `Paddle-Signature: ts=<unix>;h1=<hex>`,
HMAC-SHA256 of `"{ts}:{raw body}"` with the endpoint's secret, at least one `h1`; the SDKs'
default tolerance is five seconds (ours: five minutes).
"""

import hashlib
import hmac
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from app.db.enums import BillingInterval, BillingProviderName
from app.studio_urls import studio_url

SIGNATURE_HEADER = "Paddle-Signature"
# Paddle's SDKs default to five seconds; we allow five minutes of clock skew and delivery
# delay (M42 C7). A replayed event id is a no-op either way (stored once).
SIGNATURE_TOLERANCE_SECONDS = 300


def checkout_page_url(app_base_url: str, session_id: object) -> str:
    """M46: the studio's checkout page, where a checkout lands (the fake provider's page,
    and Paddle's success URL)."""
    return studio_url(app_base_url, f"/billing/checkout/{session_id}")


class WebhookSignatureError(Exception):
    """A webhook whose signature is missing, wrong, or too old."""


@dataclass(frozen=True)
class BillingEvent:
    """One webhook event in Paddle's shape: `data` is the entity (a subscription or a
    transaction) as Paddle sends it."""

    event_id: str
    event_type: str
    occurred_at: datetime
    data: dict[str, Any]


@dataclass(frozen=True)
class SignedWebhook:
    """A webhook as it arrives over HTTP (the fake provider makes these in process)."""

    headers: Mapping[str, str]
    body: bytes


@dataclass(frozen=True)
class CheckoutRequest:
    session_id: uuid.UUID
    user_id: uuid.UUID
    email: str | None
    price_external_id: str
    customer_external_id: str | None
    # M43: a Paddle discount from a coupon.
    discount_external_id: str | None = None


@dataclass(frozen=True)
class CheckoutStart:
    """How the studio opens the checkout: our fake page (`url`) or Paddle.js's overlay
    (`client_token`, `environment`, the price, and the custom data to send)."""

    kind: Literal["redirect", "paddle_overlay"]
    url: str | None = None
    client_token: str | None = None
    environment: str | None = None
    price_id: str | None = None
    custom_data: dict[str, str] = field(default_factory=dict)
    discount_id: str | None = None
    # M52: prefilled in Paddle's overlay, so its receipts go to the account's address.
    customer_email: str | None = None


@dataclass(frozen=True)
class SubscriptionState:
    """What the provider knows about a subscription (our copy of it)."""

    external_id: str
    customer_external_id: str
    price_external_id: str
    status: str
    period_start: datetime
    period_end: datetime
    cancel_at_period_end: bool
    custom_data: dict[str, str]


class BillingProvider(Protocol):
    @property
    def name(self) -> BillingProviderName: ...

    async def start_checkout(self, request: CheckoutRequest) -> CheckoutStart: ...

    async def change_plan(
        self, state: SubscriptionState, price_external_id: str, *, immediately: bool
    ) -> list[SignedWebhook]:
        """Upgrade now (prorated) or downgrade at the period's end. Paddle answers
        nothing (its webhooks follow); the fake provider answers the webhooks."""
        ...

    async def cancel(self, state: SubscriptionState) -> list[SignedWebhook]: ...

    async def resume(self, state: SubscriptionState) -> list[SignedWebhook]: ...

    async def subscription_snapshot(self, external_id: str) -> Mapping[str, Any] | None:
        """M52: the subscription as the provider has it now, in its webhooks' shape, read
        right after one of our changes (Paddle answers before its webhook arrives). None
        when the change's webhooks already came back in process (the fake)."""
        ...

    async def portal_url(self, customer_external_id: str) -> str | None: ...

    async def invoice_url(self, transaction_external_id: str) -> str | None:
        """M52: a link to the transaction's invoice PDF (Paddle's lasts an hour, so it is
        asked for when the user opens it); None when the provider has none (the fake)."""
        ...

    async def refund(
        self, transaction_external_id: str, *, amount_usd: Decimal | None = None
    ) -> list[SignedWebhook]:
        """A full refund (`amount_usd` None) or a partial one. Paddle approves refunds, so
        its approval comes later as a webhook."""
        ...

    # M43: the admin panel's subscription actions.
    async def cancel_now(self, state: SubscriptionState) -> list[SignedWebhook]: ...

    async def pause(self, state: SubscriptionState) -> list[SignedWebhook]: ...

    async def resume_paused(self, state: SubscriptionState) -> list[SignedWebhook]: ...

    async def extend(
        self, state: SubscriptionState, new_period_end: datetime
    ) -> list[SignedWebhook]:
        """Move the next billing date later (comp days), without billing."""
        ...

    def verify_webhook(
        self, headers: Mapping[str, str], body: bytes, *, now: datetime
    ) -> BillingEvent: ...


# --- Signatures ----------------------------------------------------------------------------


def sign(secret: str, body: bytes, timestamp: int) -> str:
    """The `Paddle-Signature` header value for `body` at `timestamp`."""
    digest = hmac.new(secret.encode(), f"{timestamp}:".encode() + body, hashlib.sha256).hexdigest()
    return f"ts={timestamp};h1={digest}"


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def verify_signature(
    secret: str,
    headers: Mapping[str, str],
    body: bytes,
    *,
    now: datetime,
    tolerance_seconds: int = SIGNATURE_TOLERANCE_SECONDS,
) -> None:
    """Raise `WebhookSignatureError` unless one `h1` of the header matches and its `ts`
    is within the tolerance."""
    value = _header(headers, SIGNATURE_HEADER)
    if not secret or not value:
        raise WebhookSignatureError("The webhook has no signature.")
    timestamp: int | None = None
    signatures: list[str] = []
    for part in value.split(";"):
        key, _, item = part.strip().partition("=")
        if key == "ts" and item.isdigit():
            timestamp = int(item)
        elif key == "h1" and item:
            signatures.append(item)
    if timestamp is None or not signatures:
        raise WebhookSignatureError("The webhook's signature header is malformed.")
    if abs(now.timestamp() - timestamp) > tolerance_seconds:
        raise WebhookSignatureError("The webhook's signature is too old.")
    expected = hmac.new(
        secret.encode(), f"{timestamp}:".encode() + body, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, signature) for signature in signatures):
        raise WebhookSignatureError("The webhook's signature does not match.")


def parse_event(body: bytes) -> BillingEvent:
    """A Paddle notification body: `event_id`, `event_type`, `occurred_at`, `data`."""
    try:
        raw = json.loads(body)
        return BillingEvent(
            event_id=str(raw["event_id"]),
            event_type=str(raw["event_type"]),
            occurred_at=datetime.fromisoformat(str(raw["occurred_at"]).replace("Z", "+00:00")),
            data=dict(raw["data"]),
        )
    except (ValueError, KeyError, TypeError) as error:
        raise WebhookSignatureError(f"The webhook's body is not an event ({error}).") from None


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def event_body(event_type: str, data: dict[str, Any], *, occurred_at: datetime) -> bytes:
    return json.dumps(
        {
            "event_id": f"evt_{uuid.uuid4().hex}",
            "event_type": event_type,
            "occurred_at": _iso(occurred_at),
            "notification_id": f"ntf_{uuid.uuid4().hex}",
            "data": data,
        },
        separators=(",", ":"),
    ).encode()


# --- The fake provider -----------------------------------------------------------------------


def next_period_end(start: datetime, interval: BillingInterval) -> datetime:
    """The end of a period starting at `start` (a month is 30 days, a year 365)."""
    return start + timedelta(days=30 if interval is BillingInterval.month else 365)


@dataclass(frozen=True)
class FakeBillingProvider:
    """Development and tests: no money moves. Every change comes back as signed webhooks
    in Paddle's format."""

    webhook_secret: str
    app_base_url: str
    # The interval of each fake price id (`fake_<plan>_<interval>`, `fake_pack_<code>`).
    name: BillingProviderName = BillingProviderName.fake

    def signed(self, event_type: str, data: dict[str, Any], *, now: datetime) -> SignedWebhook:
        body = event_body(event_type, data, occurred_at=now)
        header = sign(self.webhook_secret, body, int(now.timestamp()))
        return SignedWebhook(headers={SIGNATURE_HEADER: header}, body=body)

    async def start_checkout(self, request: CheckoutRequest) -> CheckoutStart:
        return CheckoutStart(
            kind="redirect",
            url=checkout_page_url(self.app_base_url, request.session_id),
        )

    def subscription_data(self, state: SubscriptionState) -> dict[str, Any]:
        return {
            "id": state.external_id,
            "status": state.status,
            "customer_id": state.customer_external_id,
            "items": [{"price": {"id": state.price_external_id}, "quantity": 1}],
            "current_billing_period": {
                "starts_at": _iso(state.period_start),
                "ends_at": _iso(state.period_end),
            },
            "scheduled_change": (
                {"action": "cancel", "effective_at": _iso(state.period_end)}
                if state.cancel_at_period_end
                else None
            ),
            "custom_data": state.custom_data,
        }

    def transaction_data(
        self,
        *,
        transaction_id: str,
        status: str,
        customer_id: str,
        price_external_id: str,
        amount_usd: Decimal,
        custom_data: dict[str, str],
        subscription_id: str | None,
        now: datetime,
        period: tuple[datetime, datetime] | None = None,
    ) -> dict[str, Any]:
        """M52: a subscription payment names the period it paid (`billing_period`), as
        Paddle's do."""
        return {
            "id": transaction_id,
            "status": status,
            "customer_id": customer_id,
            "subscription_id": subscription_id,
            "items": [{"price": {"id": price_external_id}, "quantity": 1}],
            "details": {"totals": {"total": str(int(amount_usd * 100)), "currency_code": "USD"}},
            "currency_code": "USD",
            "billed_at": _iso(now),
            "billing_period": (
                {"starts_at": _iso(period[0]), "ends_at": _iso(period[1])} if period else None
            ),
            "custom_data": custom_data,
        }

    async def change_plan(
        self, state: SubscriptionState, price_external_id: str, *, immediately: bool
    ) -> list[SignedWebhook]:
        if not immediately:
            # A downgrade waits for the renewal (our copy records it as scheduled).
            return []
        now = datetime.now(UTC)
        changed = SubscriptionState(**{**state.__dict__, "price_external_id": price_external_id})
        return [self.signed("subscription.updated", self.subscription_data(changed), now=now)]

    async def cancel(self, state: SubscriptionState) -> list[SignedWebhook]:
        now = datetime.now(UTC)
        changed = SubscriptionState(**{**state.__dict__, "cancel_at_period_end": True})
        return [self.signed("subscription.updated", self.subscription_data(changed), now=now)]

    async def resume(self, state: SubscriptionState) -> list[SignedWebhook]:
        now = datetime.now(UTC)
        changed = SubscriptionState(**{**state.__dict__, "cancel_at_period_end": False})
        return [self.signed("subscription.updated", self.subscription_data(changed), now=now)]

    async def subscription_snapshot(self, external_id: str) -> Mapping[str, Any] | None:
        return None

    async def invoice_url(self, transaction_external_id: str) -> str | None:
        return None

    async def portal_url(self, customer_external_id: str) -> str | None:
        return None

    async def refund(
        self, transaction_external_id: str, *, amount_usd: Decimal | None = None
    ) -> list[SignedWebhook]:
        now = datetime.now(UTC)
        data: dict[str, Any] = {
            "id": f"adj_{uuid.uuid4().hex}",
            "action": "refund",
            "status": "approved",
            "type": "full" if amount_usd is None else "partial",
            "transaction_id": transaction_external_id,
        }
        if amount_usd is not None:
            data["totals"] = {"total": str(int(amount_usd * 100)), "currency_code": "USD"}
        return [self.signed("adjustment.created", data, now=now)]

    def _changed(self, state: SubscriptionState, event: str, **changes: Any) -> SignedWebhook:
        now = datetime.now(UTC)
        changed = SubscriptionState(**{**state.__dict__, **changes})
        return self.signed(event, self.subscription_data(changed), now=now)

    async def cancel_now(self, state: SubscriptionState) -> list[SignedWebhook]:
        return [
            self._changed(
                state,
                "subscription.canceled",
                status="canceled",
                cancel_at_period_end=False,
            )
        ]

    async def pause(self, state: SubscriptionState) -> list[SignedWebhook]:
        return [self._changed(state, "subscription.paused", status="paused")]

    async def resume_paused(self, state: SubscriptionState) -> list[SignedWebhook]:
        return [self._changed(state, "subscription.resumed", status="active")]

    async def extend(
        self, state: SubscriptionState, new_period_end: datetime
    ) -> list[SignedWebhook]:
        return [self._changed(state, "subscription.updated", period_end=new_period_end)]

    def verify_webhook(
        self, headers: Mapping[str, str], body: bytes, *, now: datetime
    ) -> BillingEvent:
        verify_signature(self.webhook_secret, headers, body, now=now)
        return parse_event(body)
