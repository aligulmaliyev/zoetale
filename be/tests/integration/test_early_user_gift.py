"""M51 A and A2 (`plans/milestones/M51/M51-decisions.md`): the gift given by itself to the
users who signed up before it went live, and one code campaign at a time. Only the risky
parts: credits and races."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import CreditEntryKind, GiftKind, UserRole, UserStatus
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.billing import CreditEntry
from app.db.models.credit_gift import CreditGift, CreditGiftClaim
from app.db.models.email import EmailMessage
from app.db.models.notification import Notification
from app.db.models.user import User
from app.errors import GiftUnavailableError, InvalidTransitionError
from app.schemas.gift import CreditGiftCreate, CreditGiftUpdate, GiftName
from app.services import gifts

# Early users are older than anything else in the test database, so only this file's users
# are "early" (signed up before the gift went live at `WENT_LIVE`).
SIGNED_UP = datetime(2001, 1, 1, tzinfo=UTC)
WENT_LIVE = datetime(2001, 6, 1, tzinfo=UTC)


def _user(index: int, **changes: object) -> User:
    values: dict[str, object] = {
        "email": f"early-{uuid.uuid4().hex[:8]}-{index}@example.com",
        "google_sub": f"sub-{uuid.uuid4().hex}",
        "acknowledgements": [],
        "created_at": SIGNED_UP + timedelta(minutes=index),
    }
    return User(**(values | changes))


def _gift(*, max_claims: int = 3, is_switch_on: bool = True) -> CreditGift:
    return CreditGift(
        name={"en": "Launch gift", "az": "Start hədiyyəsi"},
        credits=500,
        kind=GiftKind.first_n,
        max_claims=max_claims,
        is_active=True,
        is_auto_grant_existing=is_switch_on,
        activated_at=WENT_LIVE,
        claims_count=0,
        note="",
    )


async def _grant_all(session: AsyncSession, gift_id: uuid.UUID) -> list[uuid.UUID]:
    """What the sweep does, on the rolled-back session: one early user at a time."""
    granted = []
    while (user := await gifts.grant_next_early_user(session, gift_id)) is not None:
        granted.append(user.id)
    return granted


async def _claimed(session: AsyncSession, gift_id: uuid.UUID) -> list[uuid.UUID | None]:
    rows = await session.scalars(
        select(CreditGiftClaim.user_id)
        .where(CreditGiftClaim.gift_id == gift_id)
        .order_by(CreditGiftClaim.claimed_at)
    )
    return list(rows)


async def test_raising_the_number_gives_it_to_exactly_the_next_early_users(
    db_session: AsyncSession,
) -> None:
    users = [_user(index) for index in range(5)]
    later = _user(9, created_at=datetime.now(UTC))
    gift = _gift(max_claims=2)
    db_session.add_all([*users, later, gift])
    await db_session.flush()

    assert await _grant_all(db_session, gift.id) == [users[0].id, users[1].id]
    gift.max_claims = 4
    await db_session.flush()
    assert await _grant_all(db_session, gift.id) == [users[2].id, users[3].id]
    # A rerun gives nothing more; someone who signed up after it went live is never "early".
    assert await _grant_all(db_session, gift.id) == []
    gift.max_claims = 10
    await db_session.flush()
    assert await _grant_all(db_session, gift.id) == [users[4].id]

    assert gift.live_since == WENT_LIVE and gift.claims_count == 5
    entries = list(
        await db_session.scalars(
            select(CreditEntry).where(CreditEntry.user_id.in_([user.id for user in users]))
        )
    )
    assert sorted(entry.delta for entry in entries) == [500] * 5
    assert {entry.kind for entry in entries} == {CreditEntryKind.gift}
    assert all(
        claim.is_automatic
        for claim in await db_session.scalars(
            select(CreditGiftClaim).where(CreditGiftClaim.gift_id == gift.id)
        )
    )
    # Each gets a pop-up in the studio.
    popups = await db_session.scalar(
        select(func.count()).where(
            Notification.user_id.in_([user.id for user in users]), Notification.is_popup
        )
    )
    assert popups == 5


async def test_never_twice_for_a_user_or_a_google_account_and_never_for_the_skipped(
    db_session: AsyncSession,
) -> None:
    claimed = _user(0)
    deleted_account_sub = f"sub-{uuid.uuid4().hex}"
    same_google_account = _user(1, google_sub=deleted_account_sub)
    admin = _user(2, role=UserRole.admin)
    disabled = _user(3, status=UserStatus.disabled)
    no_email = _user(4, email=None)
    eligible = _user(5)
    gift = _gift(max_claims=10)
    db_session.add_all([claimed, same_google_account, admin, disabled, no_email, eligible, gift])
    await db_session.flush()
    # Claimed through the pop-up, and by a deleted account of the same Google account.
    await gifts.claim(db_session, gift.id, claimed)
    db_session.add(
        CreditGiftClaim(
            gift_id=gift.id,
            user_id=None,
            google_sub=deleted_account_sub,
            email=None,
            claimed_at=WENT_LIVE,
        )
    )
    await db_session.flush()

    assert await _grant_all(db_session, gift.id) == [eligible.id]
    assert await _grant_all(db_session, gift.id) == []
    claims = await _claimed(db_session, gift.id)
    assert len(claims) == 3 and set(claims) == {claimed.id, None, eligible.id}


async def test_nothing_is_given_with_the_switch_off_or_the_gift_not_live(
    db_session: AsyncSession,
) -> None:
    user = _user(0)
    switched_off = _gift(is_switch_on=False)
    paused = _gift()
    paused.is_active = False
    later = _gift()
    later.starts_at = datetime.now(UTC) + timedelta(days=1)
    ended = _gift()
    ended.ends_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.add_all([user, switched_off, paused, later, ended])
    await db_session.flush()

    for gift in (switched_off, paused, later, ended):
        assert await gifts.grant_next_early_user(db_session, gift.id) is None
        assert await _claimed(db_session, gift.id) == []


async def test_the_sweep_and_pop_up_claims_at_once_never_give_more_than_the_number(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with committed_sessionmaker() as session:
        gift = _gift(max_claims=5)
        early = [_user(index) for index in range(8)]
        newcomers = [_user(20 + index, created_at=datetime.now(UTC)) for index in range(4)]
        session.add_all([gift, *early, *newcomers])
        await session.commit()
        gift_id = gift.id
        user_ids = [user.id for user in (*early, *newcomers)]

    async def accept(user_id: uuid.UUID) -> str:
        async with committed_sessionmaker() as session:
            user = await session.get(User, user_id)
            assert user is not None
            try:
                await gifts.claim(session, gift_id, user)
            except GiftUnavailableError as error:
                return str(error.details["reason"])
            return "claimed"

    try:
        sweeps = asyncio.gather(
            gifts.grant_gift_to_early_users(committed_sessionmaker),
            gifts.grant_gift_to_early_users(committed_sessionmaker),
        )
        accepts = asyncio.gather(*(accept(user.id) for user in newcomers))
        swept_counts, accept_outcomes = await asyncio.gather(sweeps, accepts)
        async with committed_sessionmaker() as session:
            stored = await session.get(CreditGift, gift_id)
            claims = list(
                await session.scalars(
                    select(CreditGiftClaim.user_id).where(CreditGiftClaim.gift_id == gift_id)
                )
            )
            entries = await session.scalar(
                select(func.count()).where(
                    CreditEntry.kind == CreditEntryKind.gift, CreditEntry.user_id.in_(user_ids)
                )
            )
        assert stored is not None and stored.claims_count == 5
        assert len(claims) == 5 and len(set(claims)) == 5 and entries == 5
        assert sum(swept_counts) + accept_outcomes.count("claimed") == 5
        # A rerun gives nothing new.
        assert await gifts.grant_gift_to_early_users(committed_sessionmaker) == 0
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(CreditGiftClaim).where(CreditGiftClaim.gift_id == gift_id))
            await session.execute(
                delete(AdminAuditEntry).where(AdminAuditEntry.target_id == str(gift_id))
            )
            await session.execute(delete(CreditGift).where(CreditGift.id == gift_id))
            await session.execute(delete(CreditEntry).where(CreditEntry.user_id.in_(user_ids)))
            await session.execute(delete(EmailMessage).where(EmailMessage.user_id.in_(user_ids)))
            await session.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()


# --- A2: one code campaign at a time ---------------------------------------------------------


def _code_gift(code: str, *, is_active: bool) -> CreditGift:
    return CreditGift(
        name={"en": code.title(), "az": code.title()},
        credits=100,
        kind=GiftKind.code,
        code=code,
        is_active=is_active,
        activated_at=datetime.now(UTC) if is_active else None,
        claims_count=0,
        note="",
    )


async def test_two_admins_turning_on_two_codes_at_once_leave_exactly_one_live(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    suffix = uuid.uuid4().hex[:6].upper()
    async with committed_sessionmaker() as session:
        # Other live code gifts would join the race; none are left by other tests.
        live_before = await session.scalar(
            select(func.count()).where(
                CreditGift.kind == GiftKind.code, CreditGift.is_active.is_(True)
            )
        )
        assert live_before == 0
        admins = [
            User(
                email=f"admin-{suffix}-{index}@example.com",
                role=UserRole.admin,
                acknowledgements=[],
            )
            for index in range(2)
        ]
        first, second = (
            _code_gift(f"LINKEDIN{suffix}", is_active=False),
            _code_gift(f"LAUNCH{suffix}", is_active=False),
        )
        session.add_all([*admins, first, second])
        await session.commit()
        gift_ids = [first.id, second.id]
        admin_ids = [admin.id for admin in admins]

    async def turn_on(gift_id: uuid.UUID, admin_id: uuid.UUID, pause_live_code: bool) -> str:
        async with committed_sessionmaker() as session:
            admin = await session.get(User, admin_id)
            assert admin is not None
            try:
                await gifts.update_gift(
                    session,
                    gift_id,
                    CreditGiftUpdate(is_active=True, pause_live_code=pause_live_code),
                    admin,
                )
            except InvalidTransitionError as error:
                return str(error.details.get("reason"))
            return "on"

    try:
        for pause_live_code in (False, True):
            async with committed_sessionmaker() as session:
                await session.execute(
                    update(CreditGift).where(CreditGift.id.in_(gift_ids)).values(is_active=False)
                )
                await session.commit()
            outcomes = await asyncio.gather(
                *(
                    turn_on(gift_id, admin_id, pause_live_code)
                    for gift_id, admin_id in zip(gift_ids, admin_ids, strict=True)
                )
            )
            async with committed_sessionmaker() as session:
                live = await session.scalar(
                    select(func.count()).where(
                        CreditGift.id.in_(gift_ids), CreditGift.is_active.is_(True)
                    )
                )
            assert live == 1, (pause_live_code, outcomes)
            if not pause_live_code:
                assert sorted(outcomes) == ["code_gift_live", "on"]
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(
                delete(AdminAuditEntry).where(
                    AdminAuditEntry.target_id.in_([str(gift_id) for gift_id in gift_ids])
                )
            )
            await session.execute(
                delete(AdminAuditEntry).where(AdminAuditEntry.actor_id.in_(admin_ids))
            )
            await session.execute(delete(CreditGift).where(CreditGift.id.in_(gift_ids)))
            await session.execute(delete(User).where(User.id.in_(admin_ids)))
            await session.commit()


async def test_a_paused_campaigns_code_can_no_longer_be_redeemed(
    db_session: AsyncSession,
) -> None:
    admin = User(email="root-a2@example.com", role=UserRole.admin, acknowledgements=[])
    member = _user(0, created_at=datetime.now(UTC))
    linkedin = _code_gift("LINKEDIN-A2", is_active=True)
    db_session.add_all([admin, member, linkedin])
    await db_session.flush()

    body = CreditGiftCreate(
        name=GiftName(en="Launch", az="Start"),
        credits=100,
        kind=GiftKind.code,
        code="LAUNCH-A2",
        is_active=True,
    )
    with pytest.raises(InvalidTransitionError) as refused:
        async with db_session.begin_nested():  # as the request's rollback
            await gifts.create_gift(db_session, body, admin)
    assert refused.value.details["reason"] == "code_gift_live"
    launch = await gifts.create_gift(
        db_session, body.model_copy(update={"pause_live_code": True}), admin
    )

    await db_session.refresh(linkedin)
    assert linkedin.is_active is False and launch.is_active is True
    with pytest.raises(GiftUnavailableError) as paused:
        await gifts.redeem(db_session, "LINKEDIN-A2", member)
    assert paused.value.details["reason"] == "gift_paused"
    assert (await gifts.redeem(db_session, "LAUNCH-A2", member)).credits == 100
