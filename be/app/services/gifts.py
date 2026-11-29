"""M47: credit gifts (`plans/milestones/M47/M47-decisions.md` B, C, E).

A gift adds lasting credits once per user and once per Google account. A `first_n` gift is
offered to signed-in users until `max_claims` have accepted it; a `code` gift is redeemed
with its code. A claim locks the gift row (`FOR UPDATE`), so the claims of one gift are
counted one after the other: 51 parallel accepts of a 50-slot gift give exactly 50 claims.
The unique constraints on the claims are the second guard. Slots go on accept: offering a
gift reserves nothing.

M51 (`plans/milestones/M51/M51-decisions.md`): a `first_n` gift with `is_auto_grant_existing`
also goes, by itself, to the earliest users who signed up before it went live
(`grant_gift_to_early_users`, from the billing sweep), one claim per transaction under the
same row lock; and at most one `code` gift is live at a time.
"""

import csv
import io
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, Select, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import CreditBucket, CreditEntryKind, GiftKind, UserRole, UserStatus
from app.db.models.credit_gift import CreditGift, CreditGiftClaim
from app.db.models.user import User
from app.errors import (
    GiftInvalidError,
    GiftUnavailableError,
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
)
from app.schemas.gift import (
    CreditGiftClaimRead,
    CreditGiftCreate,
    CreditGiftRead,
    CreditGiftUpdate,
    GiftEarlyUsersRead,
    GiftOfferRead,
)
from app.services import credits
from app.services.admin_service import audit, csv_cell
from app.services.coupons import CODE_PATTERN, normalize_code

logger = logging.getLogger(__name__)

# One sweep grants at most this many (the next sweep goes on).
EARLY_GRANTS_PER_SWEEP = 500
# Every change that can make a code gift active takes this transaction-level lock first, so
# two admins turning two code gifts on at once are checked one after the other (A2).
_CODE_ACTIVATION_LOCK = "SELECT pg_advisory_xact_lock(hashtext('code_gift_activation'))"


@dataclass(frozen=True)
class GiftClaimed:
    gift: CreditGift
    credits: int


def remaining(gift: CreditGift) -> int | None:
    """Slots left (None: no limit)."""
    if gift.max_claims is None:
        return None
    return max(0, gift.max_claims - gift.claims_count)


def gift_problem(gift: CreditGift, *, now: datetime) -> str | None:
    """Pure: why nobody can claim the gift now, or None."""
    if not gift.is_active:
        return "gift_paused"
    if (gift.starts_at is not None and now < gift.starts_at) or (
        gift.ends_at is not None and now >= gift.ends_at
    ):
        return "gift_expired"
    if remaining(gift) == 0:
        return "gift_all_taken"
    return None


def is_live(gift: CreditGift, *, now: datetime) -> bool:
    """Pure: active and inside its window."""
    return (
        gift.is_active
        and (gift.starts_at is None or gift.starts_at <= now)
        and (gift.ends_at is None or now < gift.ends_at)
    )


def note_live(gift: CreditGift, *, now: datetime) -> None:
    """Record the first moment the gift was live (never moved afterwards): when it was turned
    on or its window started, whichever came later, so a late sweep does not move it."""
    if gift.live_since is not None or not is_live(gift, now=now):
        return
    moments = [moment for moment in (gift.activated_at, gift.starts_at) if moment is not None]
    gift.live_since = max(moments) if moments else now


_MESSAGES = {
    "gift_paused": "This gift is paused.",
    "gift_expired": "This gift is not available any more.",
    "gift_all_taken": "All gifts have been taken.",
    "gift_already_claimed": "You have already received this gift.",
    "gift_not_for_admins": "Admins have unlimited credits and cannot claim gifts.",
}


def _unavailable(reason: str) -> GiftUnavailableError:
    return GiftUnavailableError(_MESSAGES[reason], {"reason": reason})


def _claimed_by(user: User) -> ColumnElement[bool]:
    """The claims of `user` or of their Google account."""
    conditions = [CreditGiftClaim.user_id == user.id]
    if user.google_sub is not None:
        conditions.append(CreditGiftClaim.google_sub == user.google_sub)
    return or_(*conditions)


def _open_first_n(now: datetime) -> Select[CreditGift]:
    return select(CreditGift).where(
        CreditGift.kind == GiftKind.first_n,
        CreditGift.is_active.is_(True),
        or_(CreditGift.starts_at.is_(None), CreditGift.starts_at <= now),
        or_(CreditGift.ends_at.is_(None), CreditGift.ends_at > now),
        CreditGift.claims_count < CreditGift.max_claims,
    )


async def available_for(session: AsyncSession, user: User) -> CreditGift | None:
    """The `first_n` gift to offer `user`: active, in its window, with slots left, not yet
    claimed by them or their Google account; the most credits first, then the oldest.
    Never one for an admin."""
    if user.role is UserRole.admin:
        return None
    now = datetime.now(UTC)
    claimed = select(CreditGiftClaim.gift_id).where(_claimed_by(user))
    return await session.scalar(
        _open_first_n(now)
        .where(CreditGift.id.not_in(claimed))
        .order_by(CreditGift.credits.desc(), CreditGift.created_at, CreditGift.id)
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def public_gift(session: AsyncSession) -> CreditGift | None:
    """The landing's band: the gift a new user would be offered now (no sign-in)."""
    now = datetime.now(UTC)
    return await session.scalar(
        _open_first_n(now)
        .order_by(CreditGift.credits.desc(), CreditGift.created_at, CreditGift.id)
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def _claim(
    session: AsyncSession, gift: CreditGift, user: User, *, is_automatic: bool = False
) -> GiftClaimed:
    """Claim a gift already locked by the caller. Does not commit. An automatic claim (the
    early-user grant) tells the user with a pop-up; one they made in the studio does not:
    they are looking at it."""
    if user.role is UserRole.admin:
        raise _unavailable("gift_not_for_admins")
    now = datetime.now(UTC)
    reason = gift_problem(gift, now=now)
    if reason is not None:
        raise _unavailable(reason)
    already = await session.scalar(
        select(CreditGiftClaim.id).where(CreditGiftClaim.gift_id == gift.id, _claimed_by(user))
    )
    if already is not None:
        raise _unavailable("gift_already_claimed")
    note_live(gift, now=now)
    session.add(
        CreditGiftClaim(
            gift_id=gift.id,
            user_id=user.id,
            google_sub=user.google_sub,
            email=user.email,
            claimed_at=now,
            is_automatic=is_automatic,
        )
    )
    gift.claims_count += 1
    note = gift.name.get("en") or next(iter(gift.name.values()), "")
    await credits.grant(
        session,
        user.id,
        gift.credits,
        kind=CreditEntryKind.gift,
        bucket=CreditBucket.lasting,
        is_popup=is_automatic,
        gift_name=dict(gift.name),
        note=note,
    )
    after: dict[str, object] = {"user_id": str(user.id), "credits": gift.credits}
    if is_automatic:
        after["automatic"] = True
    audit(
        session,
        user,
        "gift.claimed",
        target_type="credit_gift",
        target_id=gift.id,
        after=after,
    )
    await session.flush()
    return GiftClaimed(gift=gift, credits=gift.credits)


async def claim(session: AsyncSession, gift_id: uuid.UUID, user: User) -> GiftClaimed:
    """Accept an offered (`first_n`) gift; commits. 404 for an unknown gift or a code gift
    (codes are redeemed with their code)."""
    gift = await session.get(CreditGift, gift_id, with_for_update=True, populate_existing=True)
    if gift is None or gift.kind is not GiftKind.first_n:
        raise NotFoundError("Gift not found.")
    claimed = await _claim(session, gift, user)
    await session.commit()
    return claimed


async def redeem(session: AsyncSession, code: str, user: User) -> GiftClaimed:
    """Redeem a code gift; commits. 422 `gift_invalid` for a code no gift has."""
    normalized = normalize_code(code)
    gift = None
    if CODE_PATTERN.match(normalized):
        gift = await session.scalar(
            select(CreditGift)
            .where(CreditGift.kind == GiftKind.code, CreditGift.code == normalized)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    if gift is None:
        raise GiftInvalidError("No gift has this code.", {"reason": "gift_invalid"})
    claimed = await _claim(session, gift, user)
    await session.commit()
    return claimed


# --- M51 A: the early users ------------------------------------------------------------------


def _early_users(gift: CreditGift, cutoff: datetime) -> Select[User]:
    """Users who may get `gift` by themselves, earliest first: signed up before `cutoff`,
    not admins, active (not disabled or deleting), with an email (Google sign-in only makes
    users with a verified one), and neither they nor their Google account (deleted accounts
    too) claimed it."""
    claimed_subs = select(CreditGiftClaim.google_sub).where(
        CreditGiftClaim.gift_id == gift.id, CreditGiftClaim.google_sub.is_not(None)
    )
    claimed_users = select(CreditGiftClaim.user_id).where(
        CreditGiftClaim.gift_id == gift.id, CreditGiftClaim.user_id.is_not(None)
    )
    return (
        select(User)
        .where(
            User.created_at < cutoff,
            User.role == UserRole.user,
            User.status == UserStatus.active,
            User.email.is_not(None),
            User.id.not_in(claimed_users),
            or_(User.google_sub.is_(None), User.google_sub.not_in(claimed_subs)),
        )
        .order_by(User.created_at, User.id)
    )


async def grant_next_early_user(
    session: AsyncSession, gift_id: uuid.UUID, *, now: datetime | None = None
) -> User | None:
    """Give `gift_id` to the next early user; the caller commits. Nothing (None) unless the
    gift is a `first_n` gift with the switch on, live now, with a slot left. The gift row
    is locked first, as a pop-up claim locks it, so the two never give more than
    `max_claims`."""
    moment = now or datetime.now(UTC)
    gift = await session.get(CreditGift, gift_id, with_for_update=True, populate_existing=True)
    if (
        gift is None
        or gift.kind is not GiftKind.first_n
        or not gift.is_auto_grant_existing
        or not is_live(gift, now=moment)
    ):
        return None
    note_live(gift, now=moment)
    if remaining(gift) == 0 or gift.live_since is None:
        return None
    user = await session.scalar(_early_users(gift, gift.live_since).limit(1))
    if user is None:
        return None
    await _claim(session, gift, user, is_automatic=True)
    return user


async def grant_gift_to_early_users(
    sessionmaker: async_sessionmaker[AsyncSession], *, now: datetime | None = None
) -> int:
    """The billing sweep's step: every live `first_n` gift with the switch on goes to its
    early users, one claim per transaction, until its slots or its early users run out.
    Also records `live_since` of a gift whose window has just started. Returns how many
    were given."""
    moment = now or datetime.now(UTC)
    async with sessionmaker() as session:
        for gift in await session.scalars(
            select(CreditGift)
            .where(CreditGift.is_active.is_(True), CreditGift.live_since.is_(None))
            .with_for_update(skip_locked=True)
        ):
            note_live(gift, now=moment)
        await session.commit()
        gift_ids = list(
            await session.scalars(
                select(CreditGift.id)
                .where(
                    CreditGift.kind == GiftKind.first_n,
                    CreditGift.is_auto_grant_existing.is_(True),
                    CreditGift.is_active.is_(True),
                    CreditGift.claims_count < CreditGift.max_claims,
                )
                .order_by(CreditGift.created_at, CreditGift.id)
            )
        )
    granted = 0
    for gift_id in gift_ids:
        while granted < EARLY_GRANTS_PER_SWEEP:
            try:
                async with sessionmaker() as session:
                    user = await grant_next_early_user(session, gift_id, now=moment)
                    await session.commit()
            except Exception:
                logger.exception("Could not give gift %s to an early user", gift_id)
                break
            if user is None:
                break
            granted += 1
            logger.info("Gift %s given to early user %s", gift_id, user.id)
    return granted


async def early_users_preview(
    session: AsyncSession, gift_id: uuid.UUID, *, now: datetime | None = None
) -> GiftEarlyUsersRead:
    """What the switch would do now: the early users still to get the gift (signed up
    before it went live, or before now while it never was), how many of them get it
    (the slots left), and the slots left for new sign-ups."""
    moment = now or datetime.now(UTC)
    gift = await session.get(CreditGift, gift_id, populate_existing=True)
    if gift is None:
        raise NotFoundError("Gift not found.")
    if gift.kind is not GiftKind.first_n:
        raise InvalidInputError(
            "Only a gift for the first users can go to early users.", {"reason": "kind"}
        )
    cutoff = gift.live_since or moment
    eligible = int(
        await session.scalar(
            select(func.count()).select_from(_early_users(gift, cutoff).order_by(None).subquery())
        )
        or 0
    )
    left = remaining(gift) or 0
    will_get = min(eligible, left)
    return GiftEarlyUsersRead(
        cutoff=cutoff,
        is_cutoff_fixed=gift.live_since is not None,
        eligible=eligible,
        will_get=will_get,
        credits=gift.credits,
        slots_left_after=left - will_get,
    )


# --- M51 A2: one code campaign at a time --------------------------------------------------------


def _windows_overlap(first: CreditGift, second: CreditGift) -> bool:
    """Pure: [starts_at, ends_at) of both meet (no start: always; no end: forever)."""
    first_starts_before_second_ends = (
        first.starts_at is None or second.ends_at is None or first.starts_at < second.ends_at
    )
    second_starts_before_first_ends = (
        second.starts_at is None or first.ends_at is None or second.starts_at < first.ends_at
    )
    return first_starts_before_second_ends and second_starts_before_first_ends


def _campaign(gift: CreditGift) -> dict[str, object]:
    return {
        "id": str(gift.id),
        "name": dict(gift.name),
        "code": gift.code,
        "starts_at": gift.starts_at.isoformat() if gift.starts_at else None,
        "ends_at": gift.ends_at.isoformat() if gift.ends_at else None,
    }


async def _check_one_code_campaign(
    session: AsyncSession,
    gift: CreditGift,
    actor: User,
    *,
    pause_live_code: bool,
    now: datetime,
) -> None:
    """At most one `code` gift is live: the active code gifts' windows never meet. When
    `gift` is live now and another code gift is live, the other is paused in this
    transaction if the admin confirmed (`pause_live_code`), otherwise 409 `code_gift_live`;
    any other clash of windows is 422 `code_gift_overlap` with both windows. The caller
    holds the activation lock."""
    if gift.kind is not GiftKind.code or not gift.is_active:
        return
    others = await session.scalars(
        select(CreditGift)
        .where(
            CreditGift.kind == GiftKind.code,
            CreditGift.is_active.is_(True),
            CreditGift.id != gift.id,
        )
        .order_by(CreditGift.created_at, CreditGift.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for other in list(others):
        if not _windows_overlap(gift, other):
            continue
        if is_live(gift, now=now) and is_live(other, now=now):
            if not pause_live_code:
                raise InvalidTransitionError(
                    f"The code gift {other.code} is live. Pause it to turn this one on.",
                    {"reason": "code_gift_live", "live": _campaign(other)},
                )
            other.is_active = False
            audit(
                session,
                actor,
                "gift.paused",
                target_type="credit_gift",
                target_id=other.id,
                after={"reason": "code_gift_turned_on", "by_gift": str(gift.id)},
            )
            continue
        raise InvalidInputError(
            f"Its dates clash with the code gift {other.code}: one code gift at a time.",
            {"reason": "code_gift_overlap", "clash": _campaign(other), "gift": _campaign(gift)},
        )


# --- The admin panel (`/admin/gifts`, D) ----------------------------------------------------

_LOCKED_ONCE_CLAIMED = ("credits", "kind", "code")


def gift_read(gift: CreditGift) -> CreditGiftRead:
    return CreditGiftRead(
        id=gift.id,
        name=dict(gift.name),
        credits=gift.credits,
        kind=gift.kind,
        max_claims=gift.max_claims,
        code=gift.code,
        starts_at=gift.starts_at,
        ends_at=gift.ends_at,
        is_active=gift.is_active,
        claims_count=gift.claims_count,
        remaining=remaining(gift),
        total_credits=gift.claims_count * gift.credits,
        note=gift.note,
        is_auto_grant_existing=gift.is_auto_grant_existing,
        live_since=gift.live_since,
        automatic_claims_count=0,
        created_at=gift.created_at,
    )


def offer_read(gift: CreditGift) -> GiftOfferRead:
    return GiftOfferRead(
        id=gift.id,
        name=dict(gift.name),
        credits=gift.credits,
        max_claims=gift.max_claims,
        remaining=remaining(gift),
    )


async def list_gifts(session: AsyncSession) -> list[CreditGiftRead]:
    rows = list(
        await session.scalars(
            select(CreditGift)
            .order_by(CreditGift.created_at.desc(), CreditGift.id)
            .execution_options(populate_existing=True)
        )
    )
    automatic = {
        gift_id: count
        for gift_id, count in await session.execute(
            select(CreditGiftClaim.gift_id, func.count())
            .where(CreditGiftClaim.is_automatic.is_(True))
            .group_by(CreditGiftClaim.gift_id)
        )
    }
    return [
        gift_read(gift).model_copy(update={"automatic_claims_count": automatic.get(gift.id, 0)})
        for gift in rows
    ]


async def _read(session: AsyncSession, gift: CreditGift) -> CreditGiftRead:
    automatic = await session.scalar(
        select(func.count()).where(
            CreditGiftClaim.gift_id == gift.id, CreditGiftClaim.is_automatic.is_(True)
        )
    )
    return gift_read(gift).model_copy(update={"automatic_claims_count": int(automatic or 0)})


async def _check_code_free(session: AsyncSession, code: str, gift_id: uuid.UUID | None) -> None:
    taken = await session.scalar(
        select(CreditGift.id).where(CreditGift.code == code, CreditGift.id != gift_id)
    )
    if taken is not None:
        raise InvalidInputError("A gift with this code exists.", {"reason": "code_taken"})


def _check_shape(gift: CreditGift) -> None:
    if gift.kind is GiftKind.first_n and gift.max_claims is None:
        raise InvalidInputError(
            "A gift for the first users needs a number of gifts.", {"reason": "max_claims"}
        )
    if (gift.kind is GiftKind.code) != (gift.code is not None):
        raise InvalidInputError(
            "A code gift needs a code, and only a code gift has one.", {"reason": "code"}
        )
    if gift.max_claims is not None and gift.max_claims < gift.claims_count:
        raise InvalidInputError(
            "The number of gifts cannot be below the gifts already claimed.",
            {"reason": "max_claims", "claims_count": gift.claims_count},
        )
    if gift.starts_at and gift.ends_at and gift.ends_at <= gift.starts_at:
        raise InvalidInputError("The gift must end after it starts.", {"reason": "window"})
    if gift.is_auto_grant_existing and gift.kind is not GiftKind.first_n:
        raise InvalidInputError(
            "Only a gift for the first users can go to early users by itself.",
            {"reason": "auto_grant_kind"},
        )


async def create_gift(session: AsyncSession, body: CreditGiftCreate, actor: User) -> CreditGiftRead:
    now = datetime.now(UTC)
    if body.kind is GiftKind.code and body.is_active:
        await session.execute(text(_CODE_ACTIVATION_LOCK))
    code = normalize_code(body.code) if body.code is not None else None
    if code is not None:
        await _check_code_free(session, code, None)
    gift = CreditGift(
        name=body.name.model_dump(),
        credits=body.credits,
        kind=body.kind,
        max_claims=body.max_claims,
        code=code,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        is_active=body.is_active,
        claims_count=0,
        note=body.note,
        is_auto_grant_existing=body.is_auto_grant_existing,
        activated_at=now if body.is_active else None,
    )
    _check_shape(gift)
    note_live(gift, now=now)
    session.add(gift)
    await session.flush()
    await _check_one_code_campaign(
        session, gift, actor, pause_live_code=body.pause_live_code, now=now
    )
    await session.flush()
    await session.refresh(gift)
    read = gift_read(gift)
    audit(
        session,
        actor,
        "gift.created",
        target_type="credit_gift",
        target_id=gift.id,
        after=read.model_dump(mode="json"),
    )
    await session.commit()
    return read


async def update_gift(
    session: AsyncSession, gift_id: uuid.UUID, body: CreditGiftUpdate, actor: User
) -> CreditGiftRead:
    now = datetime.now(UTC)
    fields = body.model_fields_set
    if fields & {"is_active", "starts_at", "ends_at", "kind", "code"}:
        # A2: taken before the row, by every change that can make a code gift live.
        await session.execute(text(_CODE_ACTIVATION_LOCK))
    gift = await session.get(CreditGift, gift_id, with_for_update=True, populate_existing=True)
    if gift is None:
        raise NotFoundError("Gift not found.")
    before = (await _read(session, gift)).model_dump(mode="json")
    code = normalize_code(body.code) if body.code is not None else None
    changes = {
        "credits": body.credits,
        "kind": body.kind,
        "code": code,
    }
    if gift.claims_count > 0 and any(
        name in fields and changes[name] != getattr(gift, name) for name in _LOCKED_ONCE_CLAIMED
    ):
        raise InvalidTransitionError(
            "The credits, kind, and code of a gift cannot change once it has been claimed.",
            {"reason": "gift_has_claims"},
        )
    if "name" in fields and body.name is not None:
        gift.name = body.name.model_dump()
    if "credits" in fields and body.credits is not None:
        gift.credits = body.credits
    if "kind" in fields and body.kind is not None:
        gift.kind = body.kind
    if "code" in fields:
        if code is not None and code != gift.code:
            await _check_code_free(session, code, gift.id)
        gift.code = code
    if "max_claims" in fields:
        gift.max_claims = body.max_claims
    if "starts_at" in fields:
        gift.starts_at = body.starts_at
    if "ends_at" in fields:
        gift.ends_at = body.ends_at
    if "note" in fields and body.note is not None:
        gift.note = body.note
    if "is_auto_grant_existing" in fields and body.is_auto_grant_existing is not None:
        gift.is_auto_grant_existing = body.is_auto_grant_existing
    was_active = gift.is_active
    if "is_active" in fields and body.is_active is not None:
        gift.is_active = body.is_active
    if gift.is_active and not was_active:
        gift.activated_at = now
    _check_shape(gift)
    if fields & {"is_active", "starts_at", "ends_at", "kind", "code"}:
        await _check_one_code_campaign(
            session, gift, actor, pause_live_code=body.pause_live_code, now=now
        )
    note_live(gift, now=now)
    await session.flush()
    await session.refresh(gift)
    read = await _read(session, gift)
    after = read.model_dump(mode="json")
    if was_active != gift.is_active:
        audit(
            session,
            actor,
            "gift.resumed" if gift.is_active else "gift.paused",
            target_type="credit_gift",
            target_id=gift.id,
        )
    if {key: value for key, value in before.items() if key != "is_active"} != {
        key: value for key, value in after.items() if key != "is_active"
    }:
        audit(
            session,
            actor,
            "gift.updated",
            target_type="credit_gift",
            target_id=gift.id,
            before=before,
            after=after,
        )
    await session.commit()
    return read


async def list_claims(session: AsyncSession, gift_id: uuid.UUID) -> list[CreditGiftClaimRead]:
    if await session.get(CreditGift, gift_id) is None:
        raise NotFoundError("Gift not found.")
    rows = await session.scalars(
        select(CreditGiftClaim)
        .where(CreditGiftClaim.gift_id == gift_id)
        .order_by(CreditGiftClaim.claimed_at.desc(), CreditGiftClaim.id)
    )
    return [
        CreditGiftClaimRead(
            id=claim.id,
            user_id=claim.user_id,
            email=claim.email,
            claimed_at=claim.claimed_at,
            is_automatic=claim.is_automatic,
        )
        for claim in rows
    ]


async def claims_csv(session: AsyncSession, gift_id: uuid.UUID) -> str:
    """The gift's claims as CSV (formula-safe cells)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(("claimed_at", "user_id", "email", "how"))
    for claim in await list_claims(session, gift_id):
        how = "automatic" if claim.is_automatic else "claimed"
        writer.writerow(
            csv_cell(value)
            for value in (claim.claimed_at.isoformat(), claim.user_id, claim.email, how)
        )
    return buffer.getvalue()
