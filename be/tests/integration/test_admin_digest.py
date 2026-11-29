"""The team's daily digest numbers (`digest_numbers`) on the real test database: an empty day,
and a day with a few rows of every kind it counts. Release 1.1 failed here on every run
(`dict()` over a query result), so this runs the real queries, not a fake."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.enums import (
    CostKind,
    CreditBucket,
    CreditEntryKind,
    JobStatus,
    JobType,
    SessionScope,
    UserRole,
    UserStatus,
)
from app.db.models.billing import CreditEntry
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.platform import SignInEvent
from app.db.models.user import User
from app.services.admin_email_digest import baku_day_window, digest_numbers
from app.services.job_cancel import CANCELLED

# Days no other test writes to, so only this test's rows are counted.
EMPTY_DAY = date(2031, 3, 20)
BUSY_DAY = date(2031, 3, 14)
ADMIN_URL = "http://admin.test"


def _settings() -> Settings:
    return get_settings().model_copy(update={"backup_status_path": ""})


async def test_an_empty_day_counts_nothing(db_session: AsyncSession) -> None:
    data = await digest_numbers(
        db_session, _settings(), EMPTY_DAY, balance=None, admin_url=ADMIN_URL
    )

    assert data.day == EMPTY_DAY
    assert (data.new_users, data.active_users) == (0, 0)
    assert (data.videos_rendered, data.clips_generated, data.failed_jobs) == (0, 0, 0)
    assert data.credits_spent == 0
    assert (data.gemini_usd, data.runpod_usd, data.elevenlabs_usd) == (Decimal(0),) * 3
    assert data.runpod_balance_usd is None
    assert data.url == ADMIN_URL


async def test_a_busy_day_counts_its_rows_only(db_session: AsyncSession) -> None:
    start, end = baku_day_window(BUSY_DAY)
    inside = start + timedelta(hours=3)
    before = start - timedelta(minutes=1)

    newcomer = User(
        email=f"digest-{uuid.uuid4().hex[:8]}@example.com",
        display_name="Newcomer",
        role=UserRole.user,
        status=UserStatus.active,
        acknowledgements=[],
        created_at=inside,
    )
    old_user = User(
        email=f"digest-old-{uuid.uuid4().hex[:8]}@example.com",
        display_name="Old",
        role=UserRole.user,
        status=UserStatus.active,
        acknowledgements=[],
        created_at=before,
    )
    db_session.add_all([newcomer, old_user])
    await db_session.flush()

    def job(job_type: JobType, status: JobStatus, *, owner: User, error: str | None = None) -> Job:
        return Job(
            owner_id=owner.id,
            job_type=job_type,
            status=status,
            error_message=error,
            created_at=inside,
            finished_at=inside + timedelta(minutes=5),
        )

    db_session.add_all(
        [
            # Active: the newcomer signed in; the old user queued work that day.
            SignInEvent(
                user_id=newcomer.id, scope=SessionScope.app, method="google", created_at=inside
            ),
            job(JobType.render_video, JobStatus.succeeded, owner=old_user),
            job(JobType.render_compilation, JobStatus.succeeded, owner=old_user),
            job(JobType.generate_clip, JobStatus.succeeded, owner=old_user),
            job(JobType.generate_image, JobStatus.failed, owner=old_user, error="Boom"),
            # A cancelled job is not a failure.
            job(JobType.generate_image, JobStatus.failed, owner=old_user, error=CANCELLED),
            # A render finished the day before is not counted.
            Job(
                owner_id=old_user.id,
                job_type=JobType.render_video,
                status=JobStatus.succeeded,
                created_at=before,
                finished_at=before,
            ),
            CreditEntry(
                user_id=old_user.id,
                kind=CreditEntryKind.charge,
                bucket=CreditBucket.lasting,
                delta=-40,
                created_at=inside,
            ),
            CreditEntry(
                user_id=old_user.id,
                kind=CreditEntryKind.charge,
                bucket=CreditBucket.monthly,
                delta=-2,
                created_at=end,
            ),
        ]
    )
    for provider, cost, at in (
        ("gemini", Decimal("0.0123"), inside),
        ("runpod", Decimal("0.5000"), inside),
        ("runpod", Decimal("0.2500"), inside),
        ("runpod", None, inside),
        ("gemini", Decimal("9.0000"), end + timedelta(seconds=1)),
    ):
        db_session.add(
            GenerationCost(
                owner_id=old_user.id,
                kind=CostKind.video if provider == "runpod" else CostKind.text,
                provider=provider,
                model="test",
                cost_usd=cost,
                created_at=at,
            )
        )
    await db_session.flush()

    data = await digest_numbers(
        db_session, _settings(), BUSY_DAY, balance=None, admin_url=ADMIN_URL
    )

    assert data.new_users == 1
    assert data.active_users == 2
    assert data.videos_rendered == 2
    assert data.clips_generated == 1
    assert data.failed_jobs == 1
    assert data.credits_spent == 40
    assert data.gemini_usd == Decimal("0.0123")
    assert data.runpod_usd == Decimal("0.7500")
    assert data.elevenlabs_usd == 0
    assert start == datetime(2031, 3, 13, 20, tzinfo=UTC)  # 00:00 Baku is 20:00 UTC
