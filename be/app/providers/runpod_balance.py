"""M50: the platform RunPod account's balance, for the team's daily summary and the
low-balance alert (D7). `GET https://api.runpod.io/v2/billing/balance` with the platform's
`RUNPOD_API_KEY` (scope `billing:read`): `{"balanceAmount", "billingMode"}` (RunPod API v2
docs, 2026-11-24). A free read. Any failure is None ("Unknown"), logged, never raised."""

import logging

import httpx
from pydantic import SecretStr

from app.providers.base import RunpodBalance
from app.security.redaction import redact

logger = logging.getLogger(__name__)

RUNPOD_BALANCE_URL = "https://api.runpod.io/v2/billing/balance"


class HttpRunpodBalanceReader:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        timeout_seconds: float,
        url: str = RUNPOD_BALANCE_URL,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._url = url
        self._http_client = http_client

    async def read(self) -> RunpodBalance | None:
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            if self._http_client is not None:
                response = await self._http_client.get(
                    self._url, headers=headers, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(self._url, headers=headers)
        except httpx.HTTPError as error:
            logger.warning("Could not read the RunPod balance (%s)", type(error).__name__)
            return None
        if not response.is_success:
            logger.warning(
                "Could not read the RunPod balance: %s", redact(f"HTTP {response.status_code}")
            )
            return None
        try:
            data = response.json()
            amount = float(data["balanceAmount"])
            mode = str(data.get("billingMode") or "")
        except (ValueError, KeyError, TypeError):
            logger.warning("The RunPod balance answer was not understood")
            return None
        return RunpodBalance(amount_usd=amount, is_prepaid=mode.upper() == "PREPAID")
