"""ElevenLabs voices are a platform engine (M28): paid with the platform's key, so choosing
them, queueing their audio, and running it need an allowed role (never a Gemini key), and
their audio is priced per character and budgeted like any paid work."""

import uuid
from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.tts_providers import list_tts_providers
from app.config import Settings
from app.db.enums import JobType, ProjectStage, TtsProviderName, UserRole, UserStatus
from app.db.models.job import Job
from app.db.models.user import User
from app.errors import BudgetExceededError, EngineNotAllowedError, JobFailed
from app.providers.elevenlabs_tts import character_cost_usd
from app.schemas.voice import TtsProviderList, TtsProviderRead
from app.services import series_service, voiceover_service
from app.services.generation_access import (
    PLATFORM_ENGINE_NOT_ALLOWED_REASON,
    GenerationAccess,
    granting,
)
from app.services.project_loading import get_project
from app.services.project_service import create_project
from app.services.spending import CostEstimator, reserved_by_series
from app.services.voice_service import TtsProviders
from app.workers.handlers import JobContext, KeyBinding, bind_owner_key
from tests.factories import (
    TEST_OWNER_ID,
    add_character,
    add_line,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.integration.series_support import save

VOICE = "TestVoiceAyla0000001"
PRODUCTION = Settings(app_env="production", elevenlabs_engine="placeholder")
PRICED = Settings(
    elevenlabs_engine="elevenlabs",
    elevenlabs_api_key=SecretStr("sk_" + "0" * 48),
    elevenlabs_price_usd_per_1k_chars=0.08,
)
USER = GenerationAccess.from_settings(PRODUCTION, has_key=True, role=UserRole.user)
ADMIN = GenerationAccess.from_settings(PRODUCTION, has_key=False, role=UserRole.admin)


def _providers() -> TtsProviders:
    return TtsProviders.from_settings(
        Settings(tts_provider="placeholder", elevenlabs_engine="placeholder"), SecretStr("")
    )


async def _elevenlabs_project(db_session: AsyncSession) -> uuid.UUID:
    project = make_project(ProjectStage.voiceover)
    project.tts_provider = TtsProviderName.elevenlabs
    project.voice_name = VOICE
    add_scene(project)
    await save(db_session, project)
    return project.id


async def test_choosing_elevenlabs_needs_an_allowed_role(db_session: AsyncSession) -> None:
    async def create() -> None:
        await create_project(
            db_session,
            title="Otters",
            topic="Sea otters",
            language="en-US",
            voice_name=VOICE,
            tts_provider=TtsProviderName.elevenlabs,
            narration_style="",
            aspect_ratio="16:9",
            target_duration_seconds=30,
            style_prompt="",
            tts_providers=_providers(),
            owner_id=TEST_OWNER_ID,
        )

    series = make_series()
    await save(db_session, series)
    with granting(USER):
        with pytest.raises(EngineNotAllowedError) as refused:
            await create()
        with pytest.raises(EngineNotAllowedError):
            await series_service.update_series(
                db_session,
                series.id,
                {"tts_provider": TtsProviderName.elevenlabs},
                tts_providers=_providers(),
            )
    assert refused.value.status_code == 403
    with granting(ADMIN):
        await create()


async def test_queueing_elevenlabs_audio_needs_an_allowed_role_not_a_gemini_key(
    db_session: AsyncSession,
) -> None:
    project_id = await _elevenlabs_project(db_session)

    with granting(USER), pytest.raises(EngineNotAllowedError):
        await voiceover_service.queue_audio(
            db_session, await get_project(db_session, project_id), tts_providers=_providers()
        )
    with granting(ADMIN):
        (job,) = await voiceover_service.queue_audio(
            db_session,
            await get_project(db_session, project_id, for_update=True),
            tts_providers=_providers(),
        )

    assert job.payload["platform_engine"] is True
    assert job.payload["tts_provider"] == "elevenlabs"


async def test_the_runner_checks_the_role_before_the_platform_pays_for_speech(
    db_session: AsyncSession,
) -> None:
    member = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        role=UserRole.user,
        status=UserStatus.active,
    )
    db_session.add(member)
    await db_session.flush()
    context = replace(
        JobContext.from_settings(PRODUCTION),
        key_binding=KeyBinding(settings=PRODUCTION, master_keys=None),
    )

    def speech_job() -> Job:
        return Job(
            owner_id=member.id,
            job_type=JobType.generate_audio,
            payload={"platform_engine": True, "tts_provider": "elevenlabs"},
        )

    with pytest.raises(JobFailed) as refused:
        await bind_owner_key(db_session, speech_job(), context)
    assert refused.value.details == {"reason": "engine_not_allowed"}

    # An allowed role needs no Gemini key for it.
    member.role = UserRole.admin
    await db_session.flush()
    bound = await bind_owner_key(db_session, speech_job(), context)
    assert bound.api_key_id is None


def test_elevenlabs_audio_is_priced_per_character_tags_included() -> None:
    estimator = CostEstimator.from_settings(PRICED)

    estimate = estimator.tts(text_chars=100, provider=TtsProviderName.elevenlabs)

    # The text and room for two audio tags (32 characters).
    assert estimate == character_cost_usd(132, 0.08) == Decimal("0.01056")
    assert CostEstimator.from_settings(PRODUCTION).tts(
        text_chars=100, provider=TtsProviderName.elevenlabs
    ) == Decimal(0)


@pytest.mark.parametrize("limit", ["0.005", "1.00"])
async def test_elevenlabs_line_audio_is_reserved_against_the_series_limit(
    db_session: AsyncSession, limit: str
) -> None:
    series = make_series()
    series.tts_provider = TtsProviderName.elevenlabs
    series.voice_name = VOICE
    series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "TestVoiceBora0000002")
    episode = make_episode(series, [ada], ProjectStage.voiceover)
    scene = add_scene(episode)
    add_line(scene, ada, "A" * 100)
    await save(db_session, series, episode)
    estimator = CostEstimator.from_settings(PRICED)
    expected = estimator.tts(text_chars=100, provider=TtsProviderName.elevenlabs)

    locked = await get_project(db_session, episode.id, for_update=True)
    if Decimal(limit) < expected:
        with pytest.raises(BudgetExceededError):
            await voiceover_service.queue_audio(
                db_session, locked, tts_providers=_providers(), estimator=estimator
            )
        return
    (job,) = await voiceover_service.queue_audio(
        db_session, locked, tts_providers=_providers(), estimator=estimator
    )

    assert job.estimated_cost_usd == expected
    # Stored as NUMERIC(10, 4).
    assert await reserved_by_series(db_session, series.id) == expected.quantize(Decimal("0.0001"))


async def test_the_provider_list_offers_elevenlabs_only_to_an_allowed_role() -> None:
    def elevenlabs(listed: TtsProviderList) -> TtsProviderRead:
        return next(item for item in listed.providers if item.name == TtsProviderName.elevenlabs)

    with granting(USER):
        refused = elevenlabs(await list_tts_providers(_providers()))
    with granting(ADMIN):
        allowed = elevenlabs(await list_tts_providers(_providers()))

    assert not refused.is_available
    assert refused.unavailable_reason == PLATFORM_ENGINE_NOT_ALLOWED_REASON
    assert allowed.is_available and allowed.is_platform
