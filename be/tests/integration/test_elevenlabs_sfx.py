"""A clip's ElevenLabs sound is paid once (M31b, `plans/milestones/M31/M31b-decisions.md`): one
request per
`generate_ambience` job whatever crashes, at the price the user saw, reserved within the
series budget and recorded in the ledger at that price; a clip longer than one generation
gets one 30 s loop (priced at 30 s) repeated to its length. The real
`ElevenLabsSfxProvider` talks to an HTTP stub; no call leaves the machine. The key's
exposure scan is in `test_key_exposure.py`."""

import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    AmbienceProviderName,
    CostKind,
    JobStatus,
    VideoOperationStatus,
)
from app.db.models.ambience_operation import AmbienceOperation
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.errors import BudgetExceededError, CostChangedError, ProviderPermanentError
from app.media.probe import probe_duration_ms
from app.providers.usage import collect_usage
from app.services.animation_service import ClipContext
from app.services.clip_sound_service import queue_sound, sound_offer
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator, record_usages, reserved_by_series
from app.services.state_machine import set_job_status
from app.services.video_pricing import VideoPricing
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage
from app.workers.ambience_handler import run_ambience_job
from tests.fakes.elevenlabs_http import (
    TEST_ELEVENLABS_KEY,
    TEST_SFX_MODEL,
    TEST_SFX_PRICE_USD_PER_SECOND,
    ElevenLabsHttpStub,
    http_status,
    sound,
)
from tests.fakes.providers import FakeVideoProvider, tiny_mp4
from tests.integration.test_clip_sound import ANIMATION, episode
from tests.integration.test_runpod_clips import _sine_mp3 as sine_mp3

OS = VideoOperationStatus
PRICING = VideoPricing(sfx_price_usd_per_second=Decimal(str(TEST_SFX_PRICE_USD_PER_SECOND)))
PROMPT = "Rain drumming on a tin roof, distant thunder."


@pytest.fixture(scope="session")
def video_bytes() -> bytes:
    return asyncio.run(tiny_mp4())


@pytest.fixture(scope="session")
def mp3_bytes() -> bytes:
    return asyncio.run(sine_mp3(1.0))


class Sfx:
    """ElevenLabs Sound Effects on the HTTP stub."""

    def __init__(self, *replies: httpx.Response) -> None:
        self.http = ElevenLabsHttpStub(*replies)
        self.providers = VideoProviders(
            FakeVideoProvider(b""), ambience=self.http.sfx_provider(max_attempts=2)
        )

    @property
    def calls(self) -> int:
        return len(self.http.requests)

    def context(self) -> ClipContext:
        return ClipContext(
            video_providers=self.providers,
            estimator=CostEstimator(
                text_model=None,
                image_model=None,
                image_size="1K",
                tts_model=None,
                gemini_prices={},
                video_pricing=PRICING,
            ),
            animation=ANIMATION,
            gaps=DialogueGaps(),
        )


async def _clip(
    db_session: AsyncSession,
    storage: LocalStorage,
    video: bytes,
    *,
    limit: str = "1.00",
    duration_ms: int | None = None,
) -> tuple[uuid.UUID, VideoClipAsset]:
    """An episode clip of a scene with a sound description; its series' id."""
    project, clip = await episode(db_session, storage, video, limit)
    (scene,) = project.scenes
    scene.ambience_prompt = PROMPT
    if duration_ms is not None:
        clip.duration_ms = duration_ms
    await db_session.flush()
    assert project.series_id is not None
    return project.series_id, clip


async def _run(db_session: AsyncSession, job: Job, sfx: Sfx, storage: LocalStorage) -> None:
    """As the runner: the handler inside `collect_usage`, then every reported usage in the
    ledger, whatever the outcome."""
    with collect_usage() as usages:
        try:
            await run_ambience_job(
                db_session,
                job,
                video_providers=sfx.providers,
                storage=storage,
                animation=ANIMATION,
                pricing=PRICING,
            )
        finally:
            await record_usages(db_session, job, usages, {})
            await db_session.flush()


async def _costs(db_session: AsyncSession) -> list[GenerationCost]:
    return list(await db_session.scalars(select(GenerationCost)))


async def _operations(db_session: AsyncSession) -> list[AmbienceOperation]:
    return list(
        await db_session.scalars(
            select(AmbienceOperation).execution_options(populate_existing=True)
        )
    )


async def test_a_sound_is_made_once_at_the_price_shown_reserved_and_recorded(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes, mp3_bytes: bytes
) -> None:
    sfx = Sfx(sound(mp3_bytes))
    series_id, clip = await _clip(db_session, storage, video_bytes)
    context = sfx.context()
    offer = await sound_offer(db_session, clip.scene_id, clip.id, context)
    # 5.3 s requested at $0.002 a second.
    assert offer.problem is None
    assert offer.cost_usd == Decimal("0.0106")

    with pytest.raises(CostChangedError):
        await queue_sound(
            db_session, clip.scene_id, clip.id, context, expected_cost_usd=Decimal("0.05")
        )
    job = await queue_sound(
        db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
    )
    assert job.payload["platform_engine"] is True
    assert job.estimated_cost_usd == offer.cost_usd
    assert await reserved_by_series(db_session, series_id) == offer.cost_usd
    assert sfx.calls == 0

    await _run(db_session, job, sfx, storage)

    (request,) = sfx.http.requests
    assert request.method == "POST" and request.path == "/v1/sound-generation"
    assert request.params == {"output_format": "mp3_44100_128"}
    assert request.headers["xi-api-key"] == TEST_ELEVENLABS_KEY
    assert request.body == {
        "text": f"{PROMPT.rstrip('.')}. Ambient background sound only, with no speech, "
        "voices, talking, singing, music.",
        "duration_seconds": 5.3,
        "loop": False,
        "model_id": TEST_SFX_MODEL,
    }
    (cost,) = await _costs(db_session)
    assert (cost.kind, cost.provider, cost.model) == (
        CostKind.ambience,
        "elevenlabs",
        TEST_SFX_MODEL,
    )
    assert cost.units == {"duration_ms": 5300}
    assert cost.cost_usd == offer.cost_usd
    # Recorded: nothing more is reserved while the job still runs, nothing once it ends.
    assert await reserved_by_series(db_session, series_id) == 0
    set_job_status(job, JobStatus.running)
    set_job_status(job, JobStatus.succeeded)
    await db_session.flush()
    assert await reserved_by_series(db_session, series_id) == 0

    (operation,) = await _operations(db_session)
    assert operation.status is OS.succeeded
    assert operation.provider is AmbienceProviderName.elevenlabs_sfx
    await db_session.refresh(clip)
    assert clip.ambience_path == operation.file_path
    assert clip.ambience_path is not None
    assert abs(await probe_duration_ms(storage.resolve(clip.ambience_path)) - 5300) < 100
    # The job is done: running it again calls nothing.
    await _run(db_session, job, sfx, storage)
    assert sfx.calls == 1


async def test_past_the_series_limit_no_sound_is_queued(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    sfx = Sfx()
    series_id, clip = await _clip(db_session, storage, video_bytes, limit="0.01")
    context = sfx.context()
    offer = await sound_offer(db_session, clip.scene_id, clip.id, context)

    with pytest.raises(BudgetExceededError):
        await queue_sound(
            db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
        )

    assert await reserved_by_series(db_session, series_id) == 0
    assert sfx.calls == 0


async def test_a_crash_inside_the_call_is_never_started_again(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    def die(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    sfx = Sfx()
    sfx.http.add(die)
    _, clip = await _clip(db_session, storage, video_bytes)
    context = sfx.context()
    offer = await sound_offer(db_session, clip.scene_id, clip.id, context)
    job = await queue_sound(
        db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
    )
    with pytest.raises(asyncio.CancelledError):
        await _run(db_session, job, sfx, storage)
    assert [operation.status for operation in await _operations(db_session)] == [OS.starting]

    with pytest.raises(ProviderPermanentError) as unknown:
        await _run(db_session, job, sfx, storage)
    with pytest.raises(ProviderPermanentError):
        await _run(db_session, job, sfx, storage)

    assert "check the ElevenLabs usage" in unknown.value.message
    assert sfx.calls == 1
    assert [operation.status for operation in await _operations(db_session)] == [OS.failed]
    assert await _costs(db_session) == []


async def test_a_read_timeout_is_not_retried_and_a_rejection_charges_nothing(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    """A timeout may already have been billed: one call, never repeated. A 400 made
    nothing: it says so, and no cost is recorded either way."""

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("stub timeout", request=request)

    sfx = Sfx()
    sfx.http.add(timeout, http_status(400, '{"detail": {"message": "bad text"}}'))
    _, clip = await _clip(db_session, storage, video_bytes)
    context = sfx.context()
    offer = await sound_offer(db_session, clip.scene_id, clip.id, context)
    first = await queue_sound(
        db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
    )
    with pytest.raises(ProviderPermanentError) as maybe_charged:
        await _run(db_session, first, sfx, storage)
    assert sfx.calls == 1
    assert "check the ElevenLabs usage" in maybe_charged.value.message
    set_job_status(first, JobStatus.running)
    set_job_status(first, JobStatus.failed)
    await db_session.flush()

    second = await queue_sound(
        db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
    )
    with pytest.raises(ProviderPermanentError) as rejected:
        await _run(db_session, second, sfx, storage)

    assert sfx.calls == 2
    assert "Nothing was generated or charged" in rejected.value.message
    assert await _costs(db_session) == []


async def test_a_long_clip_gets_one_loop_priced_at_one_generation(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes, mp3_bytes: bytes
) -> None:
    sfx = Sfx(sound(mp3_bytes))
    _, clip = await _clip(db_session, storage, video_bytes, duration_ms=40_000)
    context = sfx.context()
    offer = await sound_offer(db_session, clip.scene_id, clip.id, context)
    # 30 s, the longest generation, at $0.002 a second.
    assert offer.cost_usd == Decimal("0.06")
    job = await queue_sound(
        db_session, clip.scene_id, clip.id, context, expected_cost_usd=offer.cost_usd
    )

    await _run(db_session, job, sfx, storage)

    (request,) = sfx.http.requests
    assert request.body is not None
    assert (request.body["duration_seconds"], request.body["loop"]) == (30.0, True)
    (cost,) = await _costs(db_session)
    assert cost.cost_usd == offer.cost_usd
    await db_session.refresh(clip)
    assert clip.ambience_path is not None
    # The loop is repeated to the clip's whole length.
    assert abs(await probe_duration_ms(storage.resolve(clip.ambience_path)) - 40_000) < 100
