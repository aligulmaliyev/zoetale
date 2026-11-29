"""A clip's generated sound is paid once (M31, `plans/milestones/M31/M31-decisions.md`): one `/run`
per
`generate_ambience` job whatever crashes or times out, its GPU time in the ledger (kind
`ambience`) and the series budget, the price the user saw, and the platform engine only for
allowed roles. The real `RunPodClient` talks to an HTTP stub; no call leaves the machine."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    AmbienceProviderName,
    AmbientMode,
    ContentStatus,
    CostKind,
    JobType,
    ProjectStage,
    UserRole,
    VideoOperationStatus,
    VideoProviderName,
)
from app.db.models.ambience_operation import AmbienceOperation
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import (
    BudgetExceededError,
    CostChangedError,
    EngineNotAllowedError,
    JobWait,
    ProviderPermanentError,
)
from app.media.ffmpeg import build_placeholder_ambience_arguments, run_ffmpeg
from app.providers.runpod_foley import RunPodFoleyProvider
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.clip_sound_service import queue_automatic_sound, queue_sound, sound_offer
from app.services.generation_access import GenerationAccess, granting
from app.services.project_loading import get_scene
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator, reserved_by_series
from app.services.video_pricing import VideoPricing
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, clip_path
from app.workers.ambience_handler import cancel_abandoned_sound, run_ambience_job
from tests.factories import (
    add_audio,
    add_character,
    add_clip,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeVideoProvider, tiny_mp4
from tests.fakes.runpod_http import (
    FakeObjectStorage,
    RunPodHttpStub,
    job_status,
    run_accepted,
)
from tests.integration.series_support import save

OS = VideoOperationStatus
FOLEY = AmbienceProviderName.runpod_foley.value
ANIMATION = AnimationSettings(
    max_slowdown=1.15,
    max_segments=3,
    poll_interval_seconds=7,
    operation_timeout_seconds=900,
    concurrency=2,
)
PRICING = VideoPricing(
    gpu_price_usd_per_second=Decimal("0.00037"),
    gpu_seconds_per_output_second={VideoProviderName.runpod_wan.value: 10.0, FOLEY: 4.0},
)
ENDPOINT = "foley-endpoint"
CLIP_MS = 5300
PRODUCTION = Settings(app_env="production")


@pytest.fixture(scope="session")
def flac_bytes() -> bytes:
    return asyncio.run(
        run_ffmpeg(build_placeholder_ambience_arguments(duration_ms=CLIP_MS), timeout_seconds=60)
    )


@pytest.fixture(scope="session")
def video_bytes() -> bytes:
    return asyncio.run(tiny_mp4())


class Foley:
    """The foley engine on the HTTP stub and an in-memory bucket."""

    def __init__(self, *replies: httpx.Response) -> None:
        self.http = RunPodHttpStub(*replies)
        self.bucket = FakeObjectStorage()
        self.provider = RunPodFoleyProvider(
            client=self.http.client(),
            storage=self.bucket,
            endpoint_id=ENDPOINT,
            model="mmaudio-test",
            gpu_seconds_per_output_second=4.0,
            operation_timeout_seconds=ANIMATION.operation_timeout_seconds,
        )
        self.providers = VideoProviders(FakeVideoProvider(b""), ambience=self.provider)

    @property
    def runs(self) -> int:
        return len(self.http.paths("/run"))

    def worker_finishes(self, sound: bytes) -> None:
        ((key, content_type),) = self.bucket.signed_puts.items()
        self.bucket.worker_upload(key, sound, content_type)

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


async def _finish_clip(
    db_session: AsyncSession, storage: LocalStorage, project: Project, video: bytes
) -> VideoClipAsset:
    (scene,) = project.scenes
    clip = add_clip(scene, ContentStatus.pending_approval, target_duration_ms=CLIP_MS)
    clip.provider = VideoProviderName.runpod_wan
    clip.duration_ms = CLIP_MS
    await db_session.flush()
    clip.file_path = clip_path(project.id, scene.id, clip.version)
    await storage.write_bytes(clip.file_path, video)
    await db_session.flush()
    return clip


async def narration(
    db_session: AsyncSession, storage: LocalStorage, video: bytes
) -> tuple[Project, VideoClipAsset]:
    project = make_project(ProjectStage.animation)
    scene = add_scene(project)
    scene.ambience_prompt = "Wind over a quiet lava field."
    add_image(scene, ContentStatus.approved)
    add_audio(scene, ContentStatus.approved).duration_ms = 5000
    db_session.add(project)
    await db_session.flush()
    return project, await _finish_clip(db_session, storage, project, video)


async def episode(
    db_session: AsyncSession, storage: LocalStorage, video: bytes, limit: str | None
) -> tuple[Project, VideoClipAsset]:
    series = make_series()
    series.ambient_mode = AmbientMode.keep
    if limit is not None:
        series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "Kore")
    project = make_episode(series, [ada], ProjectStage.animation)
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved)
    add_line_audio(add_line(scene, ada), ContentStatus.approved).duration_ms = 5000
    await save(db_session, series, project)
    return project, await _finish_clip(db_session, storage, project, video)


def price() -> Decimal:
    return PRICING.ambience_estimate(AmbienceProviderName.runpod_foley, output_ms=CLIP_MS)


async def queue(db_session: AsyncSession, clip: VideoClipAsset, foley: Foley) -> Job:
    return await queue_sound(
        db_session, clip.scene_id, clip.id, foley.context(), expected_cost_usd=price()
    )


async def run(db_session: AsyncSession, job: Job, foley: Foley, storage: LocalStorage) -> None:
    await run_ambience_job(
        db_session,
        job,
        video_providers=foley.providers,
        storage=storage,
        animation=ANIMATION,
        pricing=PRICING,
    )


async def operations(db_session: AsyncSession) -> list[AmbienceOperation]:
    return list(
        await db_session.scalars(
            select(AmbienceOperation).execution_options(populate_existing=True)
        )
    )


async def costs(db_session: AsyncSession) -> list[GenerationCost]:
    return list(await db_session.scalars(select(GenerationCost)))


async def started_long_ago(db_session: AsyncSession) -> None:
    await db_session.execute(
        update(AmbienceOperation).values(
            started_at=datetime.now(UTC)
            - timedelta(seconds=ANIMATION.operation_timeout_seconds + 60)
        )
    )
    await db_session.commit()


# --- One /run per sound -------------------------------------------------------------------------


async def test_a_sound_is_started_once_polled_stored_and_costed_by_gpu_time(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes, flac_bytes: bytes
) -> None:
    foley = Foley(
        run_accepted("rp-s"),
        job_status("IN_PROGRESS", job_id="rp-s"),
        job_status(
            "COMPLETED",
            job_id="rp-s",
            delay_ms=900,
            execution_ms=20000,
            output={"ok": True, "chunks": [132], "seconds": 5.28},
        ),
    )
    _, clip = await narration(db_session, storage, video_bytes)
    job = await queue(db_session, clip, foley)
    assert job.payload["platform_engine"] is True
    assert job.estimated_cost_usd == price() > 0

    with pytest.raises(JobWait):
        await run(db_session, job, foley, storage)
    foley.worker_finishes(flac_bytes)
    await run(db_session, job, foley, storage)
    await db_session.commit()

    assert foley.runs == 1
    request = foley.http.requests[0]
    assert request.path == f"/v2/{ENDPOINT}/run"
    assert request.body is not None
    assert request.body["input"]["prompt"] == "Wind over a quiet lava field."
    refreshed = await db_session.get(VideoClipAsset, clip.id, populate_existing=True)
    assert refreshed is not None
    assert refreshed.ambience_path is not None
    assert refreshed.ambience_path.endswith(f"/ambience/{job.id}.m4a")
    assert storage.resolve(refreshed.ambience_path).stat().st_size > 0
    # The clip itself does not change.
    assert refreshed.status is ContentStatus.pending_approval
    (operation,) = await operations(db_session)
    assert operation.status is OS.succeeded
    (cost,) = await costs(db_session)
    assert (cost.kind, cost.provider) == (CostKind.ambience, "runpod")
    assert cost.cost_usd == PRICING.compute_cost(20900)
    assert foley.bucket.objects == {}


async def test_a_crash_inside_run_is_never_started_again(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    def die(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    foley = Foley()
    foley.http.add(die)
    _, clip = await narration(db_session, storage, video_bytes)
    job = await queue(db_session, clip, foley)
    with pytest.raises(asyncio.CancelledError):
        await run(db_session, job, foley, storage)
    assert [op.status for op in await operations(db_session)] == [OS.starting]

    with pytest.raises(ProviderPermanentError) as unknown:
        await run(db_session, job, foley, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, foley, storage)

    assert "check the RunPod billing" in unknown.value.message
    assert foley.runs == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert await costs(db_session) == []


async def test_our_timeout_cancels_the_sound_and_records_its_gpu_time(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley(run_accepted("rp-s"), job_status("IN_QUEUE", job_id="rp-s"))
    _, clip = await narration(db_session, storage, video_bytes)
    job = await queue(db_session, clip, foley)
    with pytest.raises(JobWait):
        await run(db_session, job, foley, storage)
    await started_long_ago(db_session)
    foley.http.add(
        httpx.Response(200, json={"id": "rp-s", "status": "CANCELLED"}),
        job_status("CANCELLED", job_id="rp-s", delay_ms=2000, execution_ms=30000),
    )

    with pytest.raises(ProviderPermanentError, match="did not finish"):
        await run(db_session, job, foley, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, foley, storage)

    assert foley.runs == 1
    assert foley.http.paths("/cancel/rp-s") == [f"/v2/{ENDPOINT}/cancel/rp-s"]
    (cost,) = await costs(db_session)
    assert cost.kind is CostKind.ambience
    assert cost.cost_usd == PRICING.compute_cost(32000)


async def test_a_sound_job_that_fails_for_good_cancels_its_running_generation(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley(run_accepted("rp-s"), job_status("IN_PROGRESS", job_id="rp-s"))
    _, clip = await narration(db_session, storage, video_bytes)
    job = await queue(db_session, clip, foley)
    with pytest.raises(JobWait):
        await run(db_session, job, foley, storage)
    foley.http.add(
        httpx.Response(200, json={"id": "rp-s", "status": "CANCELLED"}),
        job_status("CANCELLED", job_id="rp-s", delay_ms=1000, execution_ms=9000),
    )

    assert await cancel_abandoned_sound(
        db_session, job.id, video_providers=foley.providers, pricing=PRICING, reason="crashed"
    )
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, foley, storage)

    assert foley.runs == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    (cost,) = await costs(db_session)
    assert cost.cost_usd == PRICING.compute_cost(10000)


# --- The price the user saw and the series budget -----------------------------------------------


async def test_a_sound_needs_the_price_the_user_saw(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley()
    _, clip = await narration(db_session, storage, video_bytes)

    offer = await sound_offer(db_session, clip.scene_id, clip.id, foley.context())
    assert (offer.cost_usd, offer.problem) == (price(), None)
    with pytest.raises(CostChangedError):
        await queue_sound(
            db_session,
            clip.scene_id,
            clip.id,
            foley.context(),
            expected_cost_usd=price() + Decimal("0.05"),
        )
    assert foley.runs == 0


async def test_sounds_past_the_series_limit_are_refused_and_reserved_within_it(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley()
    _, poor_clip = await episode(db_session, storage, video_bytes, "0.001")
    with pytest.raises(BudgetExceededError):
        await queue(db_session, poor_clip, foley)

    rich, rich_clip = await episode(db_session, storage, video_bytes, "1.00")
    await queue(db_session, rich_clip, foley)
    assert rich.series_id is not None
    assert await reserved_by_series(db_session, rich.series_id) == price()
    assert foley.runs == 0


# --- Who may use the platform engine ------------------------------------------------------------


async def test_a_platform_sound_needs_an_allowed_role(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley()
    _, clip = await narration(db_session, storage, video_bytes)
    user = GenerationAccess.from_settings(PRODUCTION, has_key=True, role=UserRole.user)
    admin = GenerationAccess.from_settings(PRODUCTION, has_key=False, role=UserRole.admin)

    with granting(user):
        offer = await sound_offer(db_session, clip.scene_id, clip.id, foley.context())
        assert offer.problem == "engine_not_allowed"
        with pytest.raises(EngineNotAllowedError) as refused:
            await queue(db_session, clip, foley)
    assert refused.value.status_code == 403
    with granting(admin):
        job = await queue(db_session, clip, foley)
    assert job.payload["platform_engine"] is True


# --- The sound that follows a RunPod clip by itself ----------------------------------------------


async def test_a_finished_runpod_clip_of_a_kept_scene_queues_its_sound_within_the_budget(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    foley = Foley()
    project, clip = await episode(db_session, storage, video_bytes, "1.00")
    _, scene = await get_scene(db_session, clip.scene_id)

    job = await queue_automatic_sound(
        db_session, project, scene, clip, video_providers=foley.providers, pricing=PRICING
    )
    assert job is not None
    assert job.job_type is JobType.generate_ambience
    assert job.payload["is_automatic"] is True
    assert project.series_id is not None
    assert await reserved_by_series(db_session, project.series_id) == price()

    poor, poor_clip = await episode(db_session, storage, video_bytes, "0.001")
    _, poor_scene = await get_scene(db_session, poor_clip.scene_id)
    assert (
        await queue_automatic_sound(
            db_session,
            poor,
            poor_scene,
            poor_clip,
            video_providers=foley.providers,
            pricing=PRICING,
        )
        is None
    )

    scene.ambient_mode = AmbientMode.drop
    assert (
        await queue_automatic_sound(
            db_session, project, scene, clip, video_providers=foley.providers, pricing=PRICING
        )
        is None
    )
    assert foley.runs == 0


async def test_no_sound_follows_a_clip_when_the_server_makes_none(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    project, clip = await episode(db_session, storage, video_bytes, None)
    _, scene = await get_scene(db_session, clip.scene_id)
    off = VideoProviders(FakeVideoProvider(b""))

    assert (
        await queue_automatic_sound(
            db_session, project, scene, clip, video_providers=off, pricing=PRICING
        )
        is None
    )
    jobs = list(
        await db_session.scalars(select(Job).where(Job.job_type == JobType.generate_ambience))
    )
    assert jobs == []
