"""M42: credits. A price in credits, two buckets (monthly first), held credits derived from
active jobs, one settlement per job capped at held + 20 %, never below zero, admins never
checked or charged, and the cached balance always equal to the ledger (also when many
requests run at once on real Postgres)."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import CostKind, CreditBucket, CreditEntryKind, JobStatus, JobType, UserRole
from app.db.models.billing import CreditEntry
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.user import User
from app.errors import InsufficientCreditsError
from app.services import credits
from app.services.credits import CreditPricing

PRICING = CreditPricing(credit_cost_usd=Decimal("0.004"), voice_design_credits=25)


async def _user(
    session: AsyncSession, *, lasting: int = 0, monthly: int = 0, role: UserRole = UserRole.user
) -> User:
    user = User(email=f"{uuid.uuid4().hex[:10]}@example.com", acknowledgements=[], role=role)
    session.add(user)
    await session.flush()
    if lasting:
        await credits.grant(session, user.id, lasting, kind=CreditEntryKind.admin_grant)
    if monthly:
        await credits.grant(
            session,
            user.id,
            monthly,
            kind=CreditEntryKind.grant_monthly,
            bucket=CreditBucket.monthly,
        )
    await session.flush()
    return user


def _job(
    owner_id: uuid.UUID,
    estimate: str | None,
    *,
    status: JobStatus = JobStatus.queued,
    job_type: JobType = JobType.generate_image,
) -> Job:
    return Job(
        owner_id=owner_id,
        job_type=job_type,
        status=status,
        payload={},
        estimated_cost_usd=Decimal(estimate) if estimate is not None else None,
    )


async def _cost(session: AsyncSession, job: Job, usd: str, kind: CostKind = CostKind.image) -> None:
    session.add(
        GenerationCost(
            owner_id=job.owner_id,
            job_id=job.id,
            kind=kind,
            provider="gemini",
            model="image-model",
            units={},
            cost_usd=Decimal(usd),
        )
    )
    await session.flush()


async def _assert_ledger_matches(session: AsyncSession, user: User) -> None:
    await session.flush()
    await session.refresh(user)
    assert await credits.ledger_sums(session, user.id) == (
        user.credits_monthly,
        user.credits_lasting,
    )


def test_a_price_is_whole_credits_rounded_up() -> None:
    assert PRICING.credits_for(None) == 0
    assert PRICING.credits_for(Decimal(0)) == 0
    assert PRICING.credits_for(Decimal("0.004")) == 1
    assert PRICING.credits_for(Decimal("0.0041")) == 2
    assert PRICING.credits_for(Decimal("0.039")) == 10
    assert PRICING.job_credits(JobType.generate_image, Decimal("0.039")) == 10
    # Voice Design has no published price: a flat amount on top.
    assert PRICING.job_credits(JobType.design_voice, None) == 25


async def test_monthly_credits_are_spent_first_and_never_below_zero(
    db_session: AsyncSession,
) -> None:
    user = await _user(db_session, lasting=100, monthly=30)

    taken = await credits.deduct(db_session, user.id, 50, kind=CreditEntryKind.admin_deduct)

    assert taken == 50
    assert (user.credits_monthly, user.credits_lasting) == (0, 80)
    assert await credits.deduct(db_session, user.id, 500, kind=CreditEntryKind.admin_deduct) == 80
    assert (user.credits_monthly, user.credits_lasting) == (0, 0)
    await _assert_ledger_matches(db_session, user)


async def test_active_jobs_hold_credits_and_finished_ones_do_not(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=100)
    db_session.add_all(
        [
            _job(user.id, "0.12"),  # 30 credits, queued
            _job(user.id, "0.04", status=JobStatus.running),  # 10 credits
            _job(user.id, "0.40", status=JobStatus.succeeded),  # finished: holds nothing
            _job(user.id, None, job_type=JobType.design_voice),  # the flat 25
        ]
    )
    await db_session.flush()

    balance = await credits.balance(db_session, user.id, PRICING)

    assert (balance.total, balance.held, balance.available) == (100, 65, 35)
    await credits.check_credits(db_session, user.id, 35, PRICING)
    with pytest.raises(InsufficientCreditsError) as refused:
        await credits.check_credits(db_session, user.id, 36, PRICING)
    assert refused.value.code == "insufficient_credits"
    assert refused.value.details == {"needed": 36, "available": 35}


async def test_the_jobs_being_queued_are_not_counted_twice(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=40)
    job = _job(user.id, "0.12")
    db_session.add(job)
    await db_session.flush()

    await credits.check_credits(db_session, user.id, 30, PRICING, exclude_job_ids=[job.id])
    with pytest.raises(InsufficientCreditsError):
        await credits.check_credits(db_session, user.id, 30, PRICING)


async def test_a_job_is_charged_its_actual_cost_once(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=100)
    job = _job(user.id, "0.12", status=JobStatus.succeeded)  # holds 30
    db_session.add(job)
    await db_session.flush()
    await _cost(db_session, job, "0.08")  # 20 credits

    settled = await credits.settle_job(db_session, job.id, PRICING)

    assert settled is not None and (settled.held, settled.cost, settled.charged) == (30, 20, 20)
    assert user.credits_lasting == 80 and job.reserved_credits == 30
    assert job.credits_settled_at is not None
    # A second settlement (a rerun, the sweeper) charges nothing.
    assert await credits.settle_job(db_session, job.id, PRICING) is None
    assert user.credits_lasting == 80
    await _assert_ledger_matches(db_session, user)


async def test_a_charge_is_capped_at_the_held_credits_plus_a_fifth(
    db_session: AsyncSession,
) -> None:
    user = await _user(db_session, lasting=1000)
    job = _job(user.id, "0.40", status=JobStatus.succeeded)  # holds 100
    db_session.add(job)
    await db_session.flush()
    await _cost(db_session, job, "2.00")  # 500 credits, far above the estimate

    settled = await credits.settle_job(db_session, job.id, PRICING)

    assert settled is not None and (settled.cost, settled.charged) == (500, 120)
    assert user.credits_lasting == 880


async def test_a_failed_job_pays_only_what_was_billed(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=100)
    nothing = _job(user.id, "0.12", status=JobStatus.failed)
    db_session.add(nothing)
    await db_session.flush()

    settled = await credits.settle_job(db_session, nothing.id, PRICING)

    assert settled is not None and settled.charged == 0 and user.credits_lasting == 100
    # Still active: never settled.
    queued = _job(user.id, "0.12")
    db_session.add(queued)
    await db_session.flush()
    assert await credits.settle_job(db_session, queued.id, PRICING) is None


async def test_a_charge_never_takes_the_balance_below_zero(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=5, monthly=5)
    job = _job(user.id, "0.12", status=JobStatus.succeeded)
    db_session.add(job)
    await db_session.flush()
    await _cost(db_session, job, "0.12")  # 30 credits

    settled = await credits.settle_job(db_session, job.id, PRICING)

    assert settled is not None and settled.charged == 10
    assert (user.credits_monthly, user.credits_lasting) == (0, 0)
    await _assert_ledger_matches(db_session, user)


async def test_admins_are_never_checked_or_charged(db_session: AsyncSession) -> None:
    admin = await _user(db_session, role=UserRole.admin)
    job = _job(admin.id, "40.00", status=JobStatus.succeeded)
    db_session.add(job)
    await db_session.flush()
    await _cost(db_session, job, "40.00")

    await credits.check_credits(db_session, admin.id, 1_000_000, PRICING)
    settled = await credits.settle_job(db_session, job.id, PRICING)

    assert settled is not None and settled.charged == 0
    assert (admin.credits_monthly, admin.credits_lasting) == (0, 0)
    entries = await db_session.scalars(select(CreditEntry).where(CreditEntry.user_id == admin.id))
    assert list(entries) == []


async def test_monthly_credits_expire_and_lasting_ones_stay(db_session: AsyncSession) -> None:
    user = await _user(db_session, lasting=40, monthly=60)

    assert await credits.expire_monthly(db_session, user.id) == 60

    assert (user.credits_monthly, user.credits_lasting) == (0, 40)
    assert await credits.expire_monthly(db_session, user.id) == 0
    await _assert_ledger_matches(db_session, user)


# --- Real concurrent sessions ------------------------------------------------------------------

Sessionmaker = async_sessionmaker[AsyncSession]


async def _queue_if_affordable(sessionmaker: Sessionmaker, user_id: uuid.UUID) -> bool:
    """What `reserve` does for one paid job: check under the lock, then store the job."""
    async with sessionmaker() as session:
        job = _job(user_id, "0.12")  # 30 credits
        session.add(job)
        await session.flush()
        try:
            await credits.check_credits(session, user_id, 30, PRICING, exclude_job_ids=[job.id])
        except InsufficientCreditsError:
            await session.rollback()
            return False
        await session.commit()
        return True


async def _settle(sessionmaker: Sessionmaker, job_id: uuid.UUID) -> None:
    async with sessionmaker() as session:
        await credits.settle_job(session, job_id, PRICING)
        await session.commit()


async def test_parallel_requests_never_spend_the_same_credits(
    committed_sessionmaker: Sessionmaker,
) -> None:
    async with committed_sessionmaker() as session:
        user = await _user(session, lasting=100)
        await session.commit()
        user_id = user.id
    try:
        queued = await asyncio.gather(
            *(_queue_if_affordable(committed_sessionmaker, user_id) for _ in range(8))
        )
        # 100 credits hold three 30-credit jobs, never a fourth.
        assert sum(queued) == 3

        async with committed_sessionmaker() as session:
            job_ids = list(await session.scalars(select(Job.id).where(Job.owner_id == user_id)))
            for job_id in job_ids:
                job = await session.get(Job, job_id)
                assert job is not None
                job.status = JobStatus.succeeded
                await _cost(session, job, "0.10")  # 25 credits each
            await session.commit()
        # Every settlement at once, twice over: each job is charged exactly once.
        await asyncio.gather(
            *(_settle(committed_sessionmaker, job_id) for job_id in job_ids + job_ids)
        )

        async with committed_sessionmaker() as session:
            final = await session.get(User, user_id)
            assert final is not None and final.credits_lasting == 100 - 3 * 25
            assert await credits.ledger_sums(session, user_id) == (0, final.credits_lasting)
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(GenerationCost).where(GenerationCost.owner_id == user_id))
            await session.execute(delete(Job).where(Job.owner_id == user_id))
            await session.execute(delete(User).where(User.id == user_id))
            await session.commit()
