"""M38 (M23): fair job claiming between users, the storage quota, and reconciliation.

Claims run in real concurrent sessions: a user with many old jobs cannot take every slot,
and two claimers never both take a user's last slot. Two uploads at once pass the quota by
at most one file. Reconciliation fixes a wrong count (hard links counted once).
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import JobStatus, JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.user import User
from app.db.models.user_storage_usage import UserStorageUsage
from app.errors import StorageQuotaExceededError
from app.services import storage_usage
from app.services.generation_access import GenerationAccess, check_can_queue, granting
from app.services.job_service import claim_next_job
from app.storage.local import LocalStorage
from app.workers.storage_sweeper import StorageSweeper
from tests.factories import TEST_OWNER_ID, make_project

Sessionmaker = async_sessionmaker[AsyncSession]


async def _queue(
    sessionmaker: Sessionmaker, owner_id: uuid.UUID, count: int, start: datetime
) -> None:
    async with sessionmaker() as session:
        project = make_project()
        project.owner_id = owner_id
        session.add(project)
        await session.flush()
        for index in range(count):
            session.add(
                Job(
                    owner_id=owner_id,
                    project_id=project.id,
                    job_type=JobType.generate_script,
                    payload={},
                    created_at=start + timedelta(seconds=index),
                    run_after=start,
                )
            )
        await session.commit()


async def _claim(sessionmaker: Sessionmaker) -> uuid.UUID | None:
    async with sessionmaker() as session:
        job = await claim_next_job(session, default_job_concurrency=2)
        return job.owner_id if job is not None else None


async def test_claims_are_fair_and_never_pass_a_users_limit(
    committed_sessionmaker: Sessionmaker,
) -> None:
    async with committed_sessionmaker() as session:
        # M42: plans would give the admin owner 3 jobs and the other user 1 (Free); this
        # test is about fairness, so both get the same limit of their own.
        other = User(email="other@example.com", acknowledgements=[], job_concurrency=2)
        session.add(other)
        await session.execute(
            update(User).where(User.id == TEST_OWNER_ID).values(job_concurrency=2)
        )
        await session.commit()
        other_id = other.id
    start = datetime.now(UTC) - timedelta(minutes=10)
    # The first user queued 5 jobs long before the other user's 2.
    await _queue(committed_sessionmaker, TEST_OWNER_ID, 5, start)
    await _queue(committed_sessionmaker, other_id, 2, start + timedelta(minutes=5))

    try:
        claimed = await asyncio.gather(*(_claim(committed_sessionmaker) for _ in range(6)))

        owners = [owner for owner in claimed if owner is not None]
        assert sorted(map(str, owners)) == sorted(
            map(str, [TEST_OWNER_ID, TEST_OWNER_ID, other_id, other_id])
        )
        async with committed_sessionmaker() as session:
            running = await session.scalars(
                select(Job.owner_id).where(Job.status == JobStatus.running)
            )
            assert sorted(map(str, running)) == sorted(map(str, owners))
            # A finished job frees its user's slot for their next one.
            await session.execute(
                update(Job)
                .where(Job.owner_id == TEST_OWNER_ID, Job.status == JobStatus.running)
                .values(status=JobStatus.succeeded)
            )
            await session.commit()
        assert await _claim(committed_sessionmaker) == TEST_OWNER_ID
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(Job).where(Job.owner_id == other_id))
            await session.execute(delete(Project).where(Project.owner_id == other_id))
            await session.execute(delete(User).where(User.id == other_id))
            await session.execute(
                update(User).where(User.id == TEST_OWNER_ID).values(job_concurrency=None)
            )
            await session.commit()


def _access(*, used: int | None = None, limit: int | None) -> GenerationAccess:
    return GenerationAccess(
        has_key=True,
        is_production=False,
        real_engines=frozenset(),
        storage_used_bytes=used,
        storage_limit_bytes=limit,
    )


def test_over_the_quota_only_work_that_writes_files_is_refused() -> None:
    with granting(_access(used=100, limit=100)):
        with pytest.raises(StorageQuotaExceededError) as raised:
            check_can_queue(JobType.generate_image)
        check_can_queue(JobType.generate_script)
    assert raised.value.details == {"used_bytes": 100, "limit_bytes": 100}

    with granting(_access(used=99, limit=100)):
        check_can_queue(JobType.generate_image)


async def test_two_uploads_at_once_pass_the_quota_by_at_most_one_file(
    committed_sessionmaker: Sessionmaker, storage: LocalStorage
) -> None:
    async with committed_sessionmaker() as session:
        session.add(
            UserStorageUsage(
                user_id=TEST_OWNER_ID,
                bytes=100,
                is_stale=False,
                reconciled_at=datetime.now(UTC),
            )
        )
        await session.commit()

    async def upload() -> bool:
        async with committed_sessionmaker() as session:
            try:
                await storage_usage.reserve_upload(session, storage, TEST_OWNER_ID, 100)
            except StorageQuotaExceededError:
                await session.rollback()
                return False
            # Still holding the row lock: the other upload waits for this commit.
            await asyncio.sleep(0.2)
            await session.commit()
            return True

    try:
        with granting(_access(limit=150)):
            results = await asyncio.gather(upload(), upload())

        assert sorted(results) == [False, True]
        async with committed_sessionmaker() as session:
            usage = await session.get(UserStorageUsage, TEST_OWNER_ID)
            assert usage is not None and usage.bytes == 200
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(UserStorageUsage))
            await session.commit()


async def test_reconciliation_fixes_drift_and_counts_hard_links_once(
    committed_sessionmaker: Sessionmaker, storage: LocalStorage
) -> None:
    async with committed_sessionmaker() as session:
        project = make_project()
        session.add(project)
        await session.flush()
        session.add(UserStorageUsage(user_id=TEST_OWNER_ID, bytes=999_999, is_stale=True))
        await session.commit()
        project_id = project.id
    await storage.write_bytes(f"projects/{project_id}/images/a.jpg", b"x" * 300)
    await storage.write_bytes(f"users/{TEST_OWNER_ID}/voice-samples/k.mp3", b"y" * 50)
    os.link(
        storage.resolve(f"projects/{project_id}/images/a.jpg"),
        storage.resolve(f"users/{TEST_OWNER_ID}/copy.jpg"),
    )

    try:
        swept = await StorageSweeper(committed_sessionmaker, storage).sweep_once()

        assert swept >= 1
        async with committed_sessionmaker() as session:
            usage = await session.get(UserStorageUsage, TEST_OWNER_ID)
            assert usage is not None
            assert usage.bytes == 350
            assert usage.is_stale is False and usage.reconciled_at is not None
            assert TEST_OWNER_ID not in await storage_usage.users_to_reconcile(
                session, everyone_after=timedelta(hours=6)
            )
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(UserStorageUsage))
            await session.commit()
