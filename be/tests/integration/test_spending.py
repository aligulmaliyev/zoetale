"""Cost control (M17): the ledger, "Spent", estimates, the series spending limit (409 with the
remaining budget), and `expected_cost_usd` for clips."""

import asyncio
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import deps
from app.config import DEFAULT_GEMINI_PRICES
from app.db.enums import (
    ContentStatus,
    CostKind,
    JobStatus,
    JobType,
    ProjectStage,
    VideoProviderName,
)
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import BudgetExceededError, CostChangedError, ProviderPermanentError
from app.providers.usage import Usage
from app.services.animation_service import AnimationSettings, ClipContext, queue_clips
from app.services.job_service import claim_next_job, fail_job
from app.services.project_loading import get_project
from app.services.render_service import DialogueGaps
from app.services.spending import (
    CostEstimator,
    check_budget,
    record_usages,
    reserved_by_series,
    spent_by_project,
    spent_by_series,
    token_cost,
    usage_cost,
)
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, image_path
from app.workers.video_handler import run_clip_job
from tests.factories import (
    TEST_OWNER_ID,
    add_character,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_series,
)
from tests.fakes.providers import FAKE_VIDEO_PRICING, FakeVideoProvider, tiny_png
from tests.integration.series_support import save

PRICED = CostEstimator(
    text_model="gemini-3.8-flash",
    image_model="gemini-3.1-flash-image",
    image_size="1K",
    tts_model="gemini-3.8-flash-tts",
    gemini_prices=DEFAULT_GEMINI_PRICES,
    video_pricing=FAKE_VIDEO_PRICING,
)


# --- Prices -----------------------------------------------------------------------------------


def test_token_costs_follow_the_pricing_page() -> None:
    text = Usage(
        CostKind.text,
        "gemini",
        "gemini-3.8-flash",
        {"input_tokens": 1_000_000, "output_tokens": 100_000, "thought_tokens": 100_000},
    )
    image = Usage(
        CostKind.image,
        "gemini",
        "gemini-3.1-flash-image",
        {"input_tokens": 0, "output_tokens": 1120, "output_image_tokens": 1120},
    )
    speech = Usage(
        CostKind.tts,
        "gemini",
        "gemini-3.8-flash-tts",
        {"input_tokens": 0, "output_tokens": 250, "output_audio_tokens": 250},
    )

    # $0.75 input + 200k x $3.75/1M output and thinking.
    assert token_cost(text, DEFAULT_GEMINI_PRICES) == Decimal("1.5000")
    # A 1K image: about $0.067; 10 s of speech: $0.00225.
    assert token_cost(image, DEFAULT_GEMINI_PRICES) == Decimal("0.0672")
    assert token_cost(speech, DEFAULT_GEMINI_PRICES) == Decimal("0.0023")
    assert token_cost(Usage(CostKind.text, "gemini", "unknown", {}), DEFAULT_GEMINI_PRICES) == 0


def test_estimates_are_zero_for_placeholders_and_follow_the_tables_otherwise() -> None:
    free = CostEstimator.free()

    assert free.text(input_chars=4000, output_tokens=500) == 0
    wan = VideoProviderName.runpod_wan
    assert free.video(provider=wan, output_ms=8000) == 0
    # 80 GPU seconds at $0.005: $0.05 per second of clip.
    assert PRICED.video(provider=wan, output_ms=8000) == Decimal("0.4000")
    assert PRICED.video(provider=VideoProviderName.placeholder, output_ms=8000) == 0
    assert PRICED.image(prompt_chars=400) == Decimal("0.0673")
    assert Decimal("0.001") < PRICED.tts(text_chars=140) < Decimal("0.01")


# --- Spent and reserved ---------------------------------------------------------------------


async def test_spent_is_counted_per_series_and_per_episode(db_session: AsyncSession) -> None:
    series = make_series()
    episode = make_episode(series, [])
    other = make_series()
    await save(db_session, series, episode, other)
    db_session.add_all(
        [
            GenerationCost(
                owner_id=TEST_OWNER_ID,
                series_id=series.id,
                kind=CostKind.image,
                provider="gemini",
                model="m",
                cost_usd=Decimal("0.07"),
            ),
            GenerationCost(
                owner_id=TEST_OWNER_ID,
                series_id=series.id,
                project_id=episode.id,
                kind=CostKind.video,
                provider="gemini",
                model="m",
                cost_usd=Decimal("0.40"),
            ),
            GenerationCost(
                owner_id=TEST_OWNER_ID,
                series_id=other.id,
                kind=CostKind.text,
                provider="gemini",
                model="m",
                cost_usd=Decimal("9"),
            ),
        ]
    )
    await db_session.flush()

    assert await spent_by_series(db_session, series.id) == Decimal("0.47")
    assert await spent_by_project(db_session, episode.id) == Decimal("0.40")


async def test_queued_and_running_jobs_are_reserved(db_session: AsyncSession) -> None:
    series = make_series()
    episode = make_episode(series, [])
    await save(db_session, series, episode)
    for owner, status, estimate in (
        (series, JobStatus.queued, "0.10"),
        (episode, JobStatus.running, "0.40"),
        (episode, JobStatus.succeeded, "5"),
    ):
        job = Job(
            owner_id=TEST_OWNER_ID,
            job_type=JobType.generate_image,
            status=status,
            estimated_cost_usd=Decimal(estimate),
            project_id=owner.id if owner is episode else None,
            series_id=owner.id if owner is series else None,
        )
        db_session.add(job)
    await db_session.flush()

    assert await reserved_by_series(db_session, series.id) == Decimal("0.50")


async def test_the_limit_counts_spent_reserved_and_the_new_estimate(
    db_session: AsyncSession,
) -> None:
    series = make_series()
    series.spending_limit_usd = Decimal("1.00")
    await save(db_session, series)
    db_session.add(
        GenerationCost(
            owner_id=TEST_OWNER_ID,
            series_id=series.id,
            kind=CostKind.video,
            provider="gemini",
            model="m",
            cost_usd=Decimal("0.60"),
        )
    )
    db_session.add(
        Job(
            owner_id=TEST_OWNER_ID,
            job_type=JobType.generate_clip,
            series_id=series.id,
            estimated_cost_usd=Decimal("0.30"),
        )
    )
    await db_session.flush()

    await check_budget(db_session, series, Decimal("0.10"), owner_id=TEST_OWNER_ID)
    with pytest.raises(BudgetExceededError) as refused:
        await check_budget(db_session, series, Decimal("0.11"), owner_id=TEST_OWNER_ID)

    assert refused.value.status_code == 409
    assert refused.value.code == "budget_exceeded"
    assert refused.value.details == {
        "remaining_usd": 0.1,
        "estimate_usd": 0.11,
        "limit_usd": 1.0,
    }
    await check_budget(db_session, None, Decimal("100"), owner_id=TEST_OWNER_ID)
    series.spending_limit_usd = None
    await check_budget(db_session, series, Decimal("100"), owner_id=TEST_OWNER_ID)


class TestPricedApi:
    @pytest.fixture(autouse=True)
    def priced(self, api_client: AsyncClient) -> None:
        api_client._transport.app.dependency_overrides[deps.get_cost_estimator] = (  # type: ignore[attr-defined]
            lambda: PRICED
        )

    async def test_paid_work_past_the_limit_is_409_with_the_remaining_budget(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        series = make_series()
        series.spending_limit_usd = Decimal("0.05")
        luna = add_character(series, "Luna", design_status=None)
        await save(db_session, series)

        response = await api_client.post(f"/characters/{luna.id}/designs/main/regenerate")

        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "budget_exceeded"
        assert error["details"]["remaining_usd"] == 0.05
        assert error["details"]["estimate_usd"] > 0.05

    async def test_paid_work_within_the_limit_is_queued_with_its_estimate(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        series = make_series()
        series.spending_limit_usd = Decimal("5")
        luna = add_character(series, "Luna", design_status=None)
        await save(db_session, series)

        response = await api_client.post(f"/characters/{luna.id}/designs/main/regenerate")

        assert response.status_code == 202
        job = await db_session.get(Job, response.json()["id"])
        assert job is not None and job.estimated_cost_usd is not None
        assert Decimal("0.05") < job.estimated_cost_usd < Decimal("0.2")


# --- Clips: the cost the user saw ----------------------------------------------------------------


async def _animated(
    db_session: AsyncSession, storage: LocalStorage, series_limit: str | None
) -> Project:
    series = make_series()
    if series_limit is not None:
        series.spending_limit_usd = Decimal(series_limit)
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.animation)
    scene = add_scene(episode)
    scene.motion_prompt = "Ada waves."
    add_image(scene, ContentStatus.approved)
    add_line_audio(add_line(scene, ada), ContentStatus.approved).duration_ms = 5000
    await save(db_session, series, episode)
    image = scene.current_image
    assert image is not None
    image.file_path = image_path(episode.id, scene.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()
    return episode


def _context(provider: FakeVideoProvider) -> ClipContext:
    return ClipContext(
        video_providers=VideoProviders.only(provider),
        estimator=PRICED,
        animation=AnimationSettings(),
        gaps=DialogueGaps(),
    )


async def test_clips_need_the_cost_the_user_saw(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode = await _animated(db_session, storage, None)
    provider = FakeVideoProvider(video=b"")
    locked = await get_project(db_session, episode.id, for_update=True)

    with pytest.raises(CostChangedError) as changed:
        await queue_clips(
            db_session,
            locked,
            _context(provider),
            include_existing=False,
            expected_cost_usd=Decimal("0.20"),
        )

    assert changed.value.details == {"estimate_usd": 0.3, "expected_usd": 0.2}


async def test_clips_past_the_series_limit_are_refused(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode = await _animated(db_session, storage, "0.25")
    locked = await get_project(db_session, episode.id, for_update=True)

    with pytest.raises(BudgetExceededError):
        await queue_clips(
            db_session,
            locked,
            _context(FakeVideoProvider(video=b"")),
            include_existing=False,
            expected_cost_usd=Decimal("0.30"),
        )


async def test_queued_clips_carry_their_estimate(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode = await _animated(db_session, storage, "1.00")
    locked = await get_project(db_session, episode.id, for_update=True)

    (job,) = await queue_clips(
        db_session,
        locked,
        _context(FakeVideoProvider(video=b"")),
        include_existing=False,
        expected_cost_usd=Decimal("0.30"),
    )

    assert job.estimated_cost_usd == Decimal("0.3000")
    assert episode.series_id is not None
    assert await reserved_by_series(db_session, episode.series_id) == Decimal("0.3000")


# --- The limit under parallel requests ----------------------------------------------------------


async def test_parallel_generate_all_clips_never_pass_the_limit_together(
    committed_api_client: AsyncClient,
    committed_sessionmaker: async_sessionmaker[AsyncSession],
    storage: LocalStorage,
) -> None:
    """Five episodes press "Generate all clips" at the same moment; each costs $0.30 and the
    series has $0.70 left: exactly two may start. The check and the reservation happen in
    one transaction under the series' budget lock, so no two requests see the same budget."""
    overrides = committed_api_client._transport.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[deps.get_cost_estimator] = lambda: PRICED
    # Priced by the provider that makes the clips (M25): a fake billed like Wan.
    overrides[deps.get_video_providers] = lambda: VideoProviders.only(FakeVideoProvider(video=b""))
    series = make_series()
    series.spending_limit_usd = Decimal("0.70")
    ada = add_character(series, "Ada", "Kore")
    episodes = [make_episode(series, [ada], ProjectStage.animation) for _ in range(5)]
    for episode in episodes:
        scene = add_scene(episode)
        scene.motion_prompt = "Ada waves."
        add_image(scene, ContentStatus.approved)
        add_line_audio(add_line(scene, ada), ContentStatus.approved).duration_ms = 5000
    async with committed_sessionmaker() as session:
        session.add_all([series, *episodes])
        await session.flush()
        for episode in episodes:
            image = episode.scenes[0].current_image
            assert image is not None
            image.file_path = image_path(episode.id, episode.scenes[0].id, 1, "image/png")
            await storage.write_bytes(image.file_path, tiny_png(64, 36))
        await session.commit()

    responses = await asyncio.gather(
        *(
            committed_api_client.post(
                f"/projects/{episode.id}/clips/generate", json={"expected_cost_usd": 0.3}
            )
            for episode in episodes
        )
    )

    codes = sorted(response.status_code for response in responses)
    assert codes == [202, 202, 409, 409, 409]
    refusals = [response.json()["error"] for response in responses if response.status_code == 409]
    assert {error["code"] for error in refusals} == {"budget_exceeded"}
    assert {error["details"]["remaining_usd"] for error in refusals} == {0.1}
    async with committed_sessionmaker() as session:
        assert await reserved_by_series(session, series.id) == Decimal("0.6000")


async def test_a_reservation_becomes_the_actual_cost(db_session: AsyncSession) -> None:
    """A running two-segment clip reserved $0.70; once its first segment ($0.40) is recorded
    only the rest stays reserved, and when the job ends nothing does."""
    series = make_series()
    series.spending_limit_usd = Decimal("1.00")
    await save(db_session, series)
    job = Job(
        owner_id=TEST_OWNER_ID,
        job_type=JobType.generate_clip,
        status=JobStatus.running,
        series_id=series.id,
        estimated_cost_usd=Decimal("0.70"),
    )
    db_session.add(job)
    await db_session.flush()
    assert await reserved_by_series(db_session, series.id) == Decimal("0.70")

    db_session.add(
        GenerationCost(
            owner_id=TEST_OWNER_ID,
            series_id=series.id,
            job_id=job.id,
            kind=CostKind.video,
            provider="runpod",
            model="wan-test",
            cost_usd=Decimal("0.40"),
        )
    )
    await db_session.flush()
    assert await reserved_by_series(db_session, series.id) == Decimal("0.30")
    assert await spent_by_series(db_session, series.id) == Decimal("0.40")
    # Spent + reserved = the estimate: nothing is counted twice.
    await check_budget(db_session, series, Decimal("0.30"), owner_id=TEST_OWNER_ID)
    with pytest.raises(BudgetExceededError):
        await check_budget(db_session, series, Decimal("0.31"), owner_id=TEST_OWNER_ID)

    job.status = JobStatus.failed
    await db_session.flush()
    assert await reserved_by_series(db_session, series.id) == Decimal("0")
    assert await spent_by_series(db_session, series.id) == Decimal("0.40")


# --- Unknown prices ---------------------------------------------------------------------------


def test_voice_design_has_an_unknown_price_not_zero() -> None:
    usage = Usage(CostKind.voice_design, "gemini", "voice-design", {"voices": 1})

    assert usage_cost(usage, DEFAULT_GEMINI_PRICES) is None


async def test_spent_says_when_it_leaves_an_unknown_price_out(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    episode = make_episode(series, [])
    await save(db_session, series, episode)
    job = Job(
        owner_id=TEST_OWNER_ID,
        job_type=JobType.design_voice,
        status=JobStatus.succeeded,
        series_id=series.id,
    )
    db_session.add(job)
    await db_session.flush()
    await record_usages(
        db_session,
        job,
        [
            Usage(CostKind.voice_design, "gemini", "voice-design", {"voices": 1}),
            Usage(CostKind.tts, "gemini", "tts", {}, cost_usd=Decimal("0.01")),
        ],
        DEFAULT_GEMINI_PRICES,
    )
    await db_session.flush()

    series_body = (await api_client.get(f"/series/{series.id}/spending")).json()
    episode_body = (await api_client.get(f"/projects/{episode.id}/spending")).json()

    assert series_body["spent_usd"] == 0.01
    assert series_body["unknown_price_kinds"] == ["voice_design"]
    assert episode_body["unknown_price_kinds"] == []
    recorded = await db_session.scalar(
        select(GenerationCost).where(GenerationCost.kind == CostKind.voice_design)
    )
    assert recorded is not None and recorded.cost_usd is None


async def test_a_rejected_start_releases_the_reservation_and_costs_nothing(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    """RunPod answers 400 at start: the clip fails, nothing is recorded as spent, and the
    reservation is released when the job fails (as the runner does)."""
    episode = await _animated(db_session, storage, "1.00")
    assert episode.series_id is not None
    provider = FakeVideoProvider(
        video=b"",
        start_error=ProviderPermanentError(
            "RunPod HTTP 400: the input is not accepted.",
            {"provider": "runpod", "status_code": 400},
        ),
    )
    locked = await get_project(db_session, episode.id, for_update=True)
    (job,) = await queue_clips(
        db_session,
        locked,
        _context(provider),
        include_existing=False,
        expected_cost_usd=Decimal("0.30"),
    )
    assert await reserved_by_series(db_session, episode.series_id) == Decimal("0.3000")
    assert job.target_id is not None
    await db_session.commit()
    assert await claim_next_job(db_session) is job

    with pytest.raises(ProviderPermanentError) as rejected:
        await run_clip_job(
            db_session,
            job.id,
            job.target_id,
            video_providers=VideoProviders.only(provider),
            storage=storage,
            animation=AnimationSettings(),
            pricing=FAKE_VIDEO_PRICING,
        )
    await fail_job(db_session, job, rejected.value)
    await db_session.flush()

    assert await reserved_by_series(db_session, episode.series_id) == Decimal("0")
    assert await spent_by_series(db_session, episode.series_id) == Decimal("0")
    clip = await db_session.get(VideoClipAsset, job.target_id)
    assert clip is not None and clip.status is ContentStatus.failed
    assert clip.error_message is not None
    assert "Nothing was generated or charged" in clip.error_message
    assert "billing" not in clip.error_message
