"""M47: credit gifts (`plans/milestones/M47/M47-decisions.md`): the studio's offer, claim,
and redeem; the landing's band (public); the admin panel's gifts (`/admin/gifts`)."""

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import AdminDep, MemberDep, SessionDep
from app.schemas.gift import (
    CreditGiftClaimRead,
    CreditGiftCreate,
    CreditGiftRead,
    CreditGiftUpdate,
    GiftAvailableRead,
    GiftClaim,
    GiftClaimResult,
    GiftEarlyUsersRead,
    GiftRedeem,
)
from app.services import gifts

router = APIRouter(prefix="/gifts", tags=["gifts"])
public_router = APIRouter(prefix="/public", tags=["public"])
admin_router = APIRouter(prefix="/admin/gifts", tags=["admin"])


@router.get("/available")
async def read_available_gift(user: MemberDep, session: SessionDep) -> GiftAvailableRead:
    """The gift to offer the signed-in user now (the pop-up), or null. Never one for an
    admin. Reserves nothing: the slot goes on accept."""
    gift = await gifts.available_for(session, user)
    return GiftAvailableRead(gift=gifts.offer_read(gift) if gift else None)


@router.post("/claim")
async def claim_gift(body: GiftClaim, user: MemberDep, session: SessionDep) -> GiftClaimResult:
    """Accept an offered gift (its id in the body: gifts belong to nobody): its credits are
    added to the lasting bucket. 409
    `gift_unavailable` (`details.reason`) when it is paused, outside its window, all taken,
    already claimed by this user or Google account, or the user is an admin."""
    claimed = await gifts.claim(session, body.gift_id, user)
    return GiftClaimResult(credits=claimed.credits, gift=gifts.offer_read(claimed.gift))


@router.post("/redeem")
async def redeem_gift(body: GiftRedeem, user: MemberDep, session: SessionDep) -> GiftClaimResult:
    """Redeem a gift code. 422 `gift_invalid` for an unknown code; otherwise as a claim."""
    claimed = await gifts.redeem(session, body.code, user)
    return GiftClaimResult(credits=claimed.credits, gift=gifts.offer_read(claimed.gift))


@public_router.get("/gift")
async def read_public_gift(session: SessionDep) -> GiftAvailableRead:
    """The landing's band (no sign-in): the gift a new user would be offered now, with the
    real number left, or null."""
    gift = await gifts.public_gift(session)
    return GiftAvailableRead(gift=gifts.offer_read(gift) if gift else None)


@admin_router.get("")
async def list_gifts(admin: AdminDep, session: SessionDep) -> list[CreditGiftRead]:
    return await gifts.list_gifts(session)


@admin_router.post("", status_code=status.HTTP_201_CREATED)
async def create_gift(
    body: CreditGiftCreate, admin: AdminDep, session: SessionDep
) -> CreditGiftRead:
    return await gifts.create_gift(session, body, admin)


@admin_router.patch("/{gift_id}")
async def update_gift(
    gift_id: uuid.UUID, body: CreditGiftUpdate, admin: AdminDep, session: SessionDep
) -> CreditGiftRead:
    """Edit, pause (`is_active: false`), or resume a gift. Credits, kind, and code are
    read-only once it has a claim (409 `gift_has_claims`). M51: one code gift is live at a
    time: 409 `code_gift_live` unless `pause_live_code` (then the other is paused), 422
    `code_gift_overlap` for scheduled dates that clash."""
    return await gifts.update_gift(session, gift_id, body, admin)


@admin_router.get("/{gift_id}/early-users")
async def preview_early_users(
    gift_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> GiftEarlyUsersRead:
    """M51 A: how many early users the switch gives the gift to now, and the slots left
    after them (`first_n` gifts only, 422 otherwise)."""
    return await gifts.early_users_preview(session, gift_id)


@admin_router.get("/{gift_id}/claims")
async def list_gift_claims(
    gift_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> list[CreditGiftClaimRead]:
    return await gifts.list_claims(session, gift_id)


@admin_router.get("/{gift_id}/claims.csv", response_class=Response)
async def export_gift_claims(gift_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> Response:
    return Response(
        content=await gifts.claims_csv(session, gift_id),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="zoetale-gift-{gift_id}.csv"'},
    )
