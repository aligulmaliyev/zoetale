"""M42 C7: Paddle Billing over HTTP with `httpx` (no SDK). Paddle's docs (2026-11-21):
`Authorization: Bearer <api key>`; `https://api.paddle.com` (live) and
`https://sandbox-api.paddle.com` (sandbox); `PATCH /subscriptions/{id}` (the whole item
list and a `proration_billing_mode`; `scheduled_change: null` removes a scheduled
cancellation), `POST /subscriptions/{id}/cancel` (`effective_from`),
`POST /customers/{id}/portal-sessions`, `POST /adjustments` (a refund). M43 (docs checked
2026-11-21): `POST /subscriptions/{id}/cancel` with `effective_from: immediately`,
`POST /subscriptions/{id}/pause` (`immediately`), `POST /subscriptions/{id}/resume`
(`immediately`, `continue_existing_billing_period`), `PATCH /subscriptions/{id}` with
`next_billed_at` and `proration_billing_mode: do_not_bill` (comp days), and a partial
refund naming the transaction's line item (`details.line_items[].id`, from
`GET /transactions/{id}`) with an amount in the currency's lowest unit. The checkout is
Paddle.js's overlay in the browser, with our checkout session in its custom data; every
outcome comes back as a signed webhook.

Every request is sent once (no retry): a timeout may already have changed the
subscription, and its webhook tells us what happened.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx

from app.db.enums import BillingProviderName
from app.errors import BillingProviderError
from app.providers.billing import (
    BillingEvent,
    CheckoutRequest,
    CheckoutStart,
    SignedWebhook,
    SubscriptionState,
    checkout_page_url,
    parse_event,
    verify_signature,
)

LIVE_BASE_URL = "https://api.paddle.com"
SANDBOX_BASE_URL = "https://sandbox-api.paddle.com"


class PaddleError(BillingProviderError):
    """Paddle refused or could not be reached (its message, never the key). M52: an
    `AppError`, so a route answers 502 `billing_provider_error` with Paddle's sentence."""


@dataclass
class PaddleBillingProvider:
    api_key: str
    webhook_secret: str
    client_token: str
    environment: str
    timeout_seconds: float = 20
    # M46: the studio's base URL, for the checkout's success URL.
    app_base_url: str = "http://localhost:3000"
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)
    name: BillingProviderName = BillingProviderName.paddle

    @property
    def base_url(self) -> str:
        return LIVE_BASE_URL if self.environment == "production" else SANDBOX_BASE_URL

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        params: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """One call to Paddle's API (also used by `scripts/paddle_sync_catalog.py`); `path`
        may be a full URL (a list's `meta.pagination.next`)."""
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=self.timeout_seconds, transport=self.transport
        ) as client:
            try:
                response = await client.request(
                    method,
                    path,
                    json=body,
                    params=params,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            except httpx.HTTPError as error:
                raise PaddleError(
                    f"Paddle could not be reached ({type(error).__name__})."
                ) from None
        if response.status_code >= 400:
            try:
                detail = response.json().get("error", {}).get("detail", "")
            except ValueError:
                detail = ""
            raise PaddleError(f"Paddle answered {response.status_code}: {detail}".strip())
        try:
            return dict(response.json())
        except ValueError:
            return {}

    async def start_checkout(self, request: CheckoutRequest) -> CheckoutStart:
        return CheckoutStart(
            kind="paddle_overlay",
            url=checkout_page_url(self.app_base_url, request.session_id),
            client_token=self.client_token,
            environment=self.environment,
            price_id=request.price_external_id,
            discount_id=request.discount_external_id,
            customer_email=request.email,
            custom_data={
                "checkout_session_id": str(request.session_id),
                "user_id": str(request.user_id),
            },
        )

    async def change_plan(
        self, state: SubscriptionState, price_external_id: str, *, immediately: bool
    ) -> list[SignedWebhook]:
        await self.request(
            "PATCH",
            f"/subscriptions/{state.external_id}",
            {
                "items": [{"price_id": price_external_id, "quantity": 1}],
                "proration_billing_mode": (
                    "prorated_immediately" if immediately else "full_next_billing_period"
                ),
            },
        )
        return []

    async def cancel(self, state: SubscriptionState) -> list[SignedWebhook]:
        await self.request(
            "POST",
            f"/subscriptions/{state.external_id}/cancel",
            {"effective_from": "next_billing_period"},
        )
        return []

    async def resume(self, state: SubscriptionState) -> list[SignedWebhook]:
        await self.request(
            "PATCH", f"/subscriptions/{state.external_id}", {"scheduled_change": None}
        )
        return []

    async def subscription_snapshot(self, external_id: str) -> Mapping[str, Any] | None:
        answer = await self.request("GET", f"/subscriptions/{external_id}")
        data = answer.get("data")
        return data if isinstance(data, dict) else None

    async def invoice_url(self, transaction_external_id: str) -> str | None:
        answer = await self.request("GET", f"/transactions/{transaction_external_id}/invoice")
        url = answer.get("data", {}).get("url")
        return str(url) if url else None

    async def portal_url(self, customer_external_id: str) -> str | None:
        answer = await self.request("POST", f"/customers/{customer_external_id}/portal-sessions")
        urls = answer.get("data", {}).get("urls", {}).get("general", {})
        overview = urls.get("overview")
        return str(overview) if overview else None

    async def refund(
        self, transaction_external_id: str, *, amount_usd: Decimal | None = None
    ) -> list[SignedWebhook]:
        body: dict[str, Any] = {
            "action": "refund",
            "transaction_id": transaction_external_id,
            "reason": "Refunded by Zoetale support",
            "type": "full" if amount_usd is None else "partial",
        }
        if amount_usd is not None:
            transaction = await self.request("GET", f"/transactions/{transaction_external_id}")
            lines = transaction.get("data", {}).get("details", {}).get("line_items") or []
            if not lines or not lines[0].get("id"):
                raise PaddleError("Paddle's transaction has no line item to refund.")
            body["items"] = [
                {
                    "item_id": str(lines[0]["id"]),
                    "type": "partial",
                    "amount": str(int(amount_usd * 100)),
                }
            ]
        await self.request("POST", "/adjustments", body)
        return []

    async def cancel_now(self, state: SubscriptionState) -> list[SignedWebhook]:
        await self.request(
            "POST",
            f"/subscriptions/{state.external_id}/cancel",
            {"effective_from": "immediately"},
        )
        return []

    async def pause(self, state: SubscriptionState) -> list[SignedWebhook]:
        await self.request(
            "POST", f"/subscriptions/{state.external_id}/pause", {"effective_from": "immediately"}
        )
        return []

    async def resume_paused(self, state: SubscriptionState) -> list[SignedWebhook]:
        await self.request(
            "POST",
            f"/subscriptions/{state.external_id}/resume",
            {"effective_from": "immediately", "on_resume": "continue_existing_billing_period"},
        )
        return []

    async def extend(
        self, state: SubscriptionState, new_period_end: datetime
    ) -> list[SignedWebhook]:
        await self.request(
            "PATCH",
            f"/subscriptions/{state.external_id}",
            {
                "next_billed_at": new_period_end.isoformat().replace("+00:00", "Z"),
                "proration_billing_mode": "do_not_bill",
            },
        )
        return []

    def verify_webhook(
        self, headers: Mapping[str, str], body: bytes, *, now: datetime
    ) -> BillingEvent:
        verify_signature(self.webhook_secret, headers, body, now=now)
        return parse_event(body)
