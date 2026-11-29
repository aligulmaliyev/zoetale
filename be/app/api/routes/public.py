"""Public routes (M38): reachable without signing in."""

import secrets

from fastapi import APIRouter, Request, status

from app.api.deps import SessionDep, SettingsDep, check_origin
from app.api.routes.billing import BillingNameDep, build_catalog
from app.schemas.billing import CatalogRead
from app.schemas.waitlist import WaitlistAccepted, WaitlistCreate
from app.services import waitlist_service

router = APIRouter(prefix="/public", tags=["public"])

# Without SESSION_SECRET (development) the address hashes use a per-process key.
_FALLBACK_SECRET = secrets.token_urlsafe(32)


@router.post("/waitlist", status_code=status.HTTP_202_ACCEPTED)
async def request_access(
    body: WaitlistCreate, request: Request, session: SessionDep, settings: SettingsDep
) -> WaitlistAccepted:
    """Ask for access to the closed beta (the landing page's form). The answer is the same
    whether the request was stored or not; 429 `rate_limited` past the hourly limit of the
    client address. The address comes from the connection: behind the deployment's proxy,
    uvicorn must trust its forwarded header (M24)."""
    check_origin(request, settings)
    address = request.client.host if request.client else "unknown"
    secret = settings.session_secret.get_secret_value() or _FALLBACK_SECRET
    await waitlist_service.submit(
        session,
        body,
        ip_hash=waitlist_service.hash_address(address, secret),
        max_per_hour=settings.waitlist_max_per_hour,
    )
    return WaitlistAccepted()


@router.get("/catalog")
async def read_public_catalog(
    session: SessionDep, settings: SettingsDep, billing: BillingNameDep
) -> CatalogRead:
    """M44: the plans and credit packs for the landing and the pricing page, read signed out.
    The same answer as `/billing/catalog`: public, not archived plans (drafts included, with
    `is_draft`) and active packs."""
    return await build_catalog(session, settings, billing)
