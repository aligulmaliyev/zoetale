"""M42 G3: jobs on the platform's shared accounts are capped across all users: claims at
once never run more Gemini jobs than its cap, and free work still runs while it is full."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import JobStatus, JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.user import User
from app.services.job_service import claim_next_job, full_provider_groups
from tests.factories import TEST_OWNER_ID, make_project

Sessionmaker = async_sessionmaker[AsyncSession]
CAPS = {"gemini": 2, "elevenlabs": 1, "runpod": 0}


async def _claim(sessionmaker: Sessionmaker) -> JobType | None:
    async with sessionmaker() as session:
        job = await claim_next_job(session, default_job_concurrency=5, provider_caps=CAPS)
        return job.job_type if job is not None else None


async def test_parallel_claims_never_pass_a_providers_cap(
    committed_sessionmaker: Sessionmaker,
) -> None:
    start = datetime.now(UTC) - timedelta(minutes=5)
    user_ids: list[uuid.UUID] = []
    async with committed_sessionmaker() as session:
        for index in range(3):
            user = User(email=f"cap{index}@example.com", acknowledgements=[], job_concurrency=5)
            session.add(user)
            await session.flush()
            user_ids.append(user.id)
            project = make_project()
            project.owner_id = user.id
            session.add(project)
            await session.flush()
            for job_type in (JobType.generate_script, JobType.generate_image):
                session.add(
                    Job(
                        owner_id=user.id,
                        project_id=project.id,
                        job_type=job_type,
                        payload={},
                        run_after=start,
                    )
                )
        # Free work of the last user: no provider, never capped.
        session.add(
            Job(
                owner_id=user_ids[-1],
                project_id=project.id,
                job_type=JobType.render_video,
                payload={},
                run_after=start,
            )
        )
        await session.commit()
    try:
        claimed = await asyncio.gather(*(_claim(committed_sessionmaker) for _ in range(7)))

        kinds = [kind for kind in claimed if kind is not None]
        assert sum(kind is not JobType.render_video for kind in kinds) == 2
        assert JobType.render_video in kinds
        async with committed_sessionmaker() as session:
            assert await full_provider_groups(session, CAPS) == ["gemini"]
            running = await session.scalars(
                select(Job.job_type).where(Job.status == JobStatus.running)
            )
            assert sorted(running) == sorted(kinds)
    finally:
        async with committed_sessionmaker() as session:
            await session.execute(delete(Job).where(Job.owner_id.in_(user_ids)))
            await session.execute(delete(Project).where(Project.owner_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()


async def test_a_platform_speech_job_counts_against_elevenlabs(db_session: AsyncSession) -> None:
    job = Job(
        owner_id=TEST_OWNER_ID,
        job_type=JobType.generate_audio,
        status=JobStatus.running,
        payload={"platform_engine": True},
    )
    db_session.add(job)
    await db_session.flush()

    assert await full_provider_groups(db_session, CAPS) == ["elevenlabs"]
    assert await full_provider_groups(db_session, {"elevenlabs": 0}) == []
