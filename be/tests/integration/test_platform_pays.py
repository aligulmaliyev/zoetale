"""M42 G: the platform pays. Every job runs with the platform's Gemini key, whoever owns
it; without that key real-engine work is `409 engine_not_configured` (M22's
`api_key_required` is gone); a user's own key can no longer be saved (410)."""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import CreditEntryKind, JobStatus, JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import EngineNotConfiguredError, ProviderTransientError
from app.providers.gemini_text import GeminiTextProvider
from app.services import credits
from app.services.generation_access import GenerationAccess, granting
from app.services.job_service import (
    RATE_LIMIT_MAX_WAITS,
    create_job,
    is_rate_limited,
    wait_for_rate_limit,
)
from app.workers.handlers import JobContext, bind_owner_key
from tests.accounts import PLAIN_KEY, account_client, account_settings, csrf, sign_in
from tests.factories import details_of

GEMINI_TEXT: dict[str, object] = {"text_provider": "gemini", "gemini_text_model": "text-model"}
PLATFORM_KEY = "platform-key-0123456789abcdef"


def _project_body() -> dict[str, object]:
    return {
        "title": "Otters",
        "topic": "Sea otters",
        "language": "en-US",
        "voice_name": "Kore",
        "aspect_ratio": "16:9",
        "style_prompt": "watercolour",
        "target_duration_seconds": 30,
    }


@pytest.fixture
async def keyless_api(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with account_client(db_session, account_settings(**GEMINI_TEXT)) as client:
        await sign_in(client)
        yield client


async def _new_project(client: AsyncClient) -> str:
    response = await client.post("/projects", json=_project_body(), headers=csrf(client))
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def test_without_the_platform_key_real_work_is_engine_not_configured(
    keyless_api: AsyncClient,
) -> None:
    project_id = await _new_project(keyless_api)

    response = await keyless_api.post(
        f"/projects/{project_id}/script/generate", headers=csrf(keyless_api)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "engine_not_configured"
    assert details_of(response) == {
        "reason": "engine_not_configured",
        "job_type": "generate_script",
    }


async def test_with_the_platform_key_every_user_can_queue(db_session: AsyncSession) -> None:
    settings = account_settings(**GEMINI_TEXT, gemini_api_key=SecretStr(PLATFORM_KEY))
    async with account_client(db_session, settings) as api:
        await sign_in(api)
        project_id = await _new_project(api)
        response = await api.post(f"/projects/{project_id}/script/generate", headers=csrf(api))

    assert response.status_code == 202, response.text


async def test_saving_a_users_own_key_is_gone(keyless_api: AsyncClient) -> None:
    response = await keyless_api.put(
        "/account/api-key", json={"api_key": PLAIN_KEY}, headers=csrf(keyless_api)
    )

    assert response.status_code == 410
    assert response.json()["error"]["code"] == "gone"


def test_in_production_real_work_needs_the_platform_key() -> None:
    production = Settings(app_env="production", text_provider="placeholder")

    with pytest.raises(EngineNotConfiguredError):
        GenerationAccess.from_settings(production, has_key=False).check_job(JobType.generate_image)
    GenerationAccess.from_settings(production, has_key=True).check_job(JobType.generate_image)
    # Free work and platform engines never need it.
    for free in (JobType.render_video, JobType.export_series_zip, JobType.generate_clip):
        GenerationAccess.from_settings(production, has_key=False).check_job(free)


def test_create_job_checks_the_request_access() -> None:
    project = Project(id=uuid.uuid4(), owner_id=uuid.uuid4())
    access = GenerationAccess.from_settings(Settings(app_env="production"), has_key=False)

    class _NoSession:
        def add(self, _item: object) -> None:
            pass

    with granting(access), pytest.raises(EngineNotConfiguredError):
        create_job(_NoSession(), project, JobType.generate_image)  # type: ignore[arg-type]


def _client_key(context: JobContext) -> str:
    provider = context.text_provider
    assert isinstance(provider, GeminiTextProvider)
    return str(provider._client._api_client.api_key)


async def test_every_job_runs_with_the_platform_key(db_session: AsyncSession) -> None:
    settings = account_settings(**GEMINI_TEXT, gemini_api_key=SecretStr(PLATFORM_KEY))
    context = JobContext.from_settings(settings)
    jobs = []
    async with (
        account_client(db_session, settings) as ada,
        account_client(db_session, settings) as max_,
    ):
        for client, email in ((ada, "ada@example.com"), (max_, "max@example.com")):
            await sign_in(client, email)
            project_id = await _new_project(client)
            response = await client.post(
                f"/projects/{project_id}/script/generate", headers=csrf(client)
            )
            assert response.status_code == 202, response.text
            job = await db_session.scalar(
                select(Job).where(Job.id == uuid.UUID(response.json()["id"]))
            )
            assert job is not None and job.status is JobStatus.queued
            jobs.append(job)

    for job in jobs:
        bound = await bind_owner_key(db_session, job, context)
        assert _client_key(bound) == PLATFORM_KEY and bound.api_key_id is None


def _rate_limited_job(job_type: JobType = JobType.generate_script) -> Job:
    return Job(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        job_type=job_type,
        status=JobStatus.running,
        payload={},
        attempts=1,
        wait_count=0,
    )


def test_a_429_waits_in_the_queue_with_backoff_then_fails() -> None:
    error = ProviderTransientError("Gemini HTTP 429: slow down", {"status_code": 429})
    assert is_rate_limited(error)
    assert not is_rate_limited(ProviderTransientError("Gemini HTTP 503", {"status_code": 503}))
    job = _rate_limited_job()
    delays = []
    for _ in range(RATE_LIMIT_MAX_WAITS):
        before = job.wait_count
        assert wait_for_rate_limit(job)
        assert job.status is JobStatus.queued and job.attempts == 0
        assert job.wait_count == before + 1
        delays.append(job.payload["rate_limit_waits"])
        job.status, job.attempts = JobStatus.running, 1
    assert delays == [1, 2, 3, 4, 5]
    # The sixth 429 fails the job.
    assert not wait_for_rate_limit(job)


def test_paid_operations_keep_their_own_rules() -> None:
    for job_type in (JobType.generate_clip, JobType.generate_ambience):
        assert not wait_for_rate_limit(_rate_limited_job(job_type))


async def test_without_enough_credits_paid_work_is_refused(db_session: AsyncSession) -> None:
    settings = account_settings(
        text_provider="gemini",
        gemini_text_model="gemini-3.8-flash",
        gemini_api_key=SecretStr(PLATFORM_KEY),
    )
    async with account_client(db_session, settings) as api:
        me = await sign_in(api)
        project_id = await _new_project(api)
        # The Free plan's 250 credits are spent.
        await credits.deduct(
            db_session, uuid.UUID(str(me["id"])), 250, kind=CreditEntryKind.admin_deduct
        )
        await db_session.flush()
        response = await api.post(f"/projects/{project_id}/script/generate", headers=csrf(api))

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "insufficient_credits"
    assert error["details"]["available"] == 0 and error["details"]["needed"] > 0
