"""Requests for access from the landing page (M38 E, closed beta).

Nobody is signed in here. A request is stored at most once per pending email, a filled
honeypot stores nothing, and one client address may send `WAITLIST_MAX_PER_HOUR` requests
an hour (429). The address is kept only as a keyed hash. Nothing is emailed.
"""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import WaitlistStatus
from app.db.models.waitlist_request import WaitlistRequest
from app.errors import RateLimitedError, seconds_until
from app.schemas.waitlist import WaitlistCreate
from app.services.auth_service import normalize_email

_RATE_WINDOW = timedelta(hours=1)


def hash_address(address: str, secret: str) -> str:
    """A keyed hash of the client address: enough to count its requests, not to read it."""
    return hmac.new(secret.encode(), address.encode(), hashlib.sha256).hexdigest()


async def submit(
    session: AsyncSession,
    body: WaitlistCreate,
    *,
    ip_hash: str,
    max_per_hour: int,
) -> WaitlistRequest | None:
    """Store a request (commits) and return it, or None when nothing was stored (a bot, or
    an email already waiting). 429 past the hourly limit of the address."""
    if body.website.strip():
        return None
    now = datetime.now(UTC)
    since = now - _RATE_WINDOW
    recent, oldest = (
        await session.execute(
            select(func.count(), func.min(WaitlistRequest.created_at)).where(
                WaitlistRequest.ip_hash == ip_hash, WaitlistRequest.created_at >= since
            )
        )
    ).one()
    if (recent or 0) >= max_per_hour:
        raise RateLimitedError(
            "Too many requests. Try again later.",
            retry_after_seconds=seconds_until(oldest + _RATE_WINDOW, now) if oldest else None,
        )
    email = normalize_email(body.email)
    already_waiting = await session.scalar(
        select(WaitlistRequest.id).where(
            WaitlistRequest.email == email, WaitlistRequest.status == WaitlistStatus.pending
        )
    )
    if already_waiting is not None:
        return None
    source = {
        key: value.strip()
        for key, value in (
            ("utm_source", body.utm_source),
            ("utm_medium", body.utm_medium),
            ("utm_campaign", body.utm_campaign),
            ("referrer", body.referrer),
        )
        if value.strip()
    }
    request = WaitlistRequest(
        source=source,
        name=body.name.strip(),
        email=email,
        wants=body.wants.strip(),
        company=body.company.strip(),
        locale=body.locale.strip() or "en",
        ip_hash=ip_hash,
    )
    session.add(request)
    await session.commit()
    return request
