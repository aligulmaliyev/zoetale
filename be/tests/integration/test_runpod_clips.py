"""RunPod clips never pay twice (M25, CLAUDE.md §8): one `/run` per clip segment, whatever
crashes, times out, or is cancelled; compute costs (delayTime + executionTime, or the
estimate when RunPod forgot the job) reach the ledger and the series budget; and the
platform engines are open only to allowed roles. The real `RunPodClient` talks to an HTTP
stub; no call leaves the machine."""

import array
import asyncio
import dataclasses
import io
import uuid
import wave
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    ClipSource,
    ContentStatus,
    JobType,
    ProjectStage,
    UserRole,
    UserStatus,
    VideoOperationStatus,
    VideoProviderName,
    VideoResolution,
)
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.user import User
from app.db.models.video_operation import VideoOperation
from app.errors import (
    BudgetExceededError,
    EngineNotAllowedError,
    JobFailed,
    JobWait,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.media.ffmpeg import run_ffmpeg
from app.providers.base import GeneratedImage, VideoNag, VideoRequest
from app.providers.runpod_video import (
    RunPodVideoProvider,
    build_job_input,
    talking_head_capabilities,
    wan_capabilities,
)
from app.services.animation_service import (
    AnimationSettings,
    ClipContext,
    estimate_project,
    queue_clips,
)
from app.services.clip_generation import WAN_NAG_PROMPT
from app.services.generation_access import (
    GenerationAccess,
    granting,
    may_use_platform_engines,
)
from app.services.job_service import claim_next_job, mark_job_succeeded
from app.services.project_loading import get_project
from app.services.render_service import DialogueGaps
from app.services.scene_service import update_scene
from app.services.spending import CostEstimator, reserved_by_series, spent_by_series
from app.services.video_pricing import VideoPricing
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, image_path, line_audio_path
from app.workers.handlers import JobContext, KeyBinding, bind_owner_key
from app.workers.video_handler import (
    DOWNLOAD_RETRY_SECONDS,
    cancel_abandoned_operations,
    download_wait_seconds,
    run_clip_job,
)
from tests.factories import (
    add_audio,
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeVideoProvider, tiny_mp4, tiny_png
from tests.fakes.runpod_http import (
    FakeObjectStorage,
    RunPodHttpStub,
    http_status,
    job_status,
    raise_error,
    run_accepted,
)
from tests.integration.series_support import save

OS = VideoOperationStatus
WAN = VideoProviderName.runpod_wan
ANIMATION = AnimationSettings(
    max_slowdown=1.15,
    max_segments=3,
    poll_interval_seconds=7,
    operation_timeout_seconds=900,
    concurrency=2,
)
PRICING = VideoPricing(
    gpu_price_usd_per_second=Decimal("0.00037"),
    gpu_seconds_per_output_second={WAN.value: 10.0},
)
ENDPOINT = "wan-endpoint"


@pytest.fixture(scope="session")
def video_bytes() -> bytes:
    return asyncio.run(tiny_mp4())


class RunPod:
    """The Wan engine on the HTTP stub and an in-memory bucket."""

    def __init__(self, *replies: httpx.Response) -> None:
        self.http = RunPodHttpStub(*replies)
        self.bucket = FakeObjectStorage()
        self.provider = RunPodVideoProvider(
            WAN,
            client=self.http.client(),
            storage=self.bucket,
            endpoint_id=ENDPOINT,
            capabilities=wan_capabilities("wan-test"),
            gpu_seconds_per_output_second=10.0,
            operation_timeout_seconds=ANIMATION.operation_timeout_seconds,
        )
        self.providers = VideoProviders(self.provider)

    @property
    def runs(self) -> int:
        return len(self.http.paths("/run"))

    def worker_finishes(self, video: bytes) -> None:
        """What the worker does: PUT the clip with exactly the signed Content-Type."""
        ((key, content_type),) = self.bucket.signed_puts.items()
        self.bucket.worker_upload(key, video, content_type)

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


async def _write_images(db_session: AsyncSession, storage: LocalStorage, project: Project) -> None:
    for scene in project.scenes:
        image = scene.current_image
        assert image is not None
        image.file_path = image_path(project.id, scene.id, 1, "image/png")
        await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()


async def narration(db_session: AsyncSession, storage: LocalStorage) -> Project:
    """A narration project at the Animation stage, one 5 s scene."""
    project = make_project(ProjectStage.animation)
    scene = add_scene(project)
    scene.motion_prompt = "The lava glows and slowly flows to the right."
    add_image(scene, ContentStatus.approved)
    add_audio(scene, ContentStatus.approved).duration_ms = 5000
    db_session.add(project)
    await db_session.flush()
    await _write_images(db_session, storage, project)
    return project


async def budgeted_episode(
    db_session: AsyncSession, storage: LocalStorage, limit: str | None
) -> Project:
    series = make_series()
    if limit is not None:
        series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.animation)
    scene = add_scene(episode)
    scene.motion_prompt = "A woman in a red coat waves."
    add_image(scene, ContentStatus.approved)
    add_line_audio(add_line(scene, ada), ContentStatus.approved).duration_ms = 5000
    await save(db_session, series, episode)
    await _write_images(db_session, storage, episode)
    return episode


async def estimate(db_session: AsyncSession, project: Project, runpod: RunPod) -> Decimal:
    locked = await get_project(db_session, project.id)
    return sum(
        (item.cost_usd for item in estimate_project(locked, runpod.context(), scope="missing")),
        Decimal(0),
    )


async def queue(db_session: AsyncSession, project: Project, runpod: RunPod) -> Job:
    expected = await estimate(db_session, project, runpod)
    locked = await get_project(db_session, project.id, for_update=True)
    (job,) = await queue_clips(
        db_session, locked, runpod.context(), include_existing=False, expected_cost_usd=expected
    )
    return job


async def run(db_session: AsyncSession, job: Job, runpod: RunPod, storage: LocalStorage) -> None:
    assert job.target_id is not None
    await run_clip_job(
        db_session,
        job.id,
        job.target_id,
        video_providers=runpod.providers,
        storage=storage,
        animation=ANIMATION,
        pricing=PRICING,
    )


async def operations(db_session: AsyncSession) -> list[VideoOperation]:
    return list(
        await db_session.scalars(
            select(VideoOperation)
            .order_by(VideoOperation.segment_index)
            .execution_options(populate_existing=True)
        )
    )


async def costs(db_session: AsyncSession) -> list[GenerationCost]:
    return list(await db_session.scalars(select(GenerationCost)))


async def clip_of(db_session: AsyncSession, job: Job) -> VideoClipAsset:
    clip = await db_session.get(VideoClipAsset, job.target_id, populate_existing=True)
    assert clip is not None
    return clip


async def started_long_ago(db_session: AsyncSession) -> None:
    await db_session.execute(
        update(VideoOperation).values(
            started_at=datetime.now(UTC)
            - timedelta(seconds=ANIMATION.operation_timeout_seconds + 60)
        )
    )
    await db_session.commit()


# --- One /run per segment -------------------------------------------------------------------


async def test_a_clip_is_queued_once_polled_and_costed_by_compute_time(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    runpod = RunPod(
        run_accepted("rp-1"),
        job_status("IN_PROGRESS", job_id="rp-1"),
        job_status(
            "COMPLETED",
            job_id="rp-1",
            delay_ms=1200,
            execution_ms=40000,
            output={"ok": True, "frames": 89, "seconds": 5.5},
        ),
    )
    job = await queue(db_session, await narration(db_session, storage), runpod)

    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.worker_finishes(video_bytes)
    await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    request = runpod.http.requests[0]
    assert request.path == f"/v2/{ENDPOINT}/run"
    assert request.body is not None
    job_input, policy = request.body["input"], request.body["policy"]
    # 5 s of audio + 300 ms padding, in whole Wan frames (16 fps, 4n + 1).
    assert (job_input["num_frames"], job_input["fps"]) == (89, 16)
    assert job_input["output_content_type"] == "video/mp4"
    assert policy["executionTimeout"] <= ANIMATION.operation_timeout_seconds * 1000
    assert policy["ttl"] == ANIMATION.operation_timeout_seconds * 1000

    clip = await clip_of(db_session, job)
    assert clip.status is ContentStatus.pending_approval
    assert clip.provider is WAN
    (cost,) = await costs(db_session)
    assert cost.provider == "runpod"
    assert cost.cost_usd == PRICING.compute_cost(41200) == Decimal("0.0152")
    assert cost.units["delay_ms"] == 1200
    assert cost.units["execution_ms"] == 40000
    assert cost.units["gpu_seconds"] == 41.2
    assert "estimated" not in cost.units
    # Inputs and output are deleted from the bucket once downloaded.
    assert runpod.bucket.objects == {}


async def test_a_crash_inside_run_is_never_started_again(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    """The row is committed as `starting`, then the process dies inside `/run`."""

    def die(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    runpod = RunPod()
    runpod.http.add(die)
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(asyncio.CancelledError):
        await run(db_session, job, runpod, storage)
    assert [op.status for op in await operations(db_session)] == [OS.starting]

    with pytest.raises(ProviderPermanentError) as unknown:
        await run(db_session, job, runpod, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, runpod, storage)

    assert "check the RunPod billing" in unknown.value.message
    assert runpod.runs == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert await costs(db_session) == []


@pytest.mark.parametrize(
    "reply",
    [raise_error(httpx.ReadTimeout), http_status(500), http_status(503)],
    ids=["timeout", "500", "503"],
)
async def test_a_run_that_may_have_reached_runpod_is_not_retried(
    db_session: AsyncSession, storage: LocalStorage, reply: httpx.Response
) -> None:
    runpod = RunPod()
    runpod.http.add(reply)
    job = await queue(db_session, await narration(db_session, storage), runpod)

    with pytest.raises(ProviderPermanentError) as failed:
        await run(db_session, job, runpod, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    assert "may have started anyway" in failed.value.message
    assert "check the RunPod billing" in failed.value.message
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert await costs(db_session) == []


async def test_a_failed_upload_starts_nothing_and_charges_nothing(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()

    async def unreachable(key: str, data: bytes, content_type: str) -> None:
        raise ProviderPermanentError("R2 HTTP 403: denied", {"provider": "r2", "status_code": 403})

    runpod.bucket.put = unreachable  # type: ignore[method-assign]
    job = await queue(db_session, await narration(db_session, storage), runpod)

    with pytest.raises(ProviderPermanentError) as failed:
        await run(db_session, job, runpod, storage)

    assert runpod.runs == 0
    assert "Nothing was generated or charged" in failed.value.message
    assert await costs(db_session) == []


async def test_an_upload_lost_to_the_network_waits_and_tries_again(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    """M37: R2 unreachable twice, then reachable: the clip waits 30 s, then 60 s (the
    `starting` row deleted each time, nothing started), and `/run` is called exactly once."""
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    real_put = runpod.bucket.put
    failures = 2

    async def flaky(key: str, data: bytes, content_type: str) -> None:
        nonlocal failures
        if failures > 0:
            failures -= 1
            raise ProviderTransientError(
                "ConnectError: [Errno 8] nodename nor servname provided", {"provider": "r2"}
            )
        await real_put(key, data, content_type)

    runpod.bucket.put = flaky  # type: ignore[method-assign]
    job = await queue(db_session, await narration(db_session, storage), runpod)

    delays = []
    for _ in range(3):
        with pytest.raises(JobWait) as waited:
            await run(db_session, job, runpod, storage)
        delays.append(waited.value.delay_seconds)
        await db_session.refresh(job)

    assert delays[:2] == [30, 60]
    assert runpod.runs == 1
    assert job.payload["upload_retries"] == 2
    assert [op.status for op in await operations(db_session)] == [OS.running]


async def test_an_upload_that_keeps_failing_fails_the_clip_after_three_retries(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()

    async def unreachable(key: str, data: bytes, content_type: str) -> None:
        raise ProviderTransientError("ConnectError: no route", {"provider": "r2"})

    runpod.bucket.put = unreachable  # type: ignore[method-assign]
    job = await queue(db_session, await narration(db_session, storage), runpod)

    delays = []
    for _ in range(3):
        with pytest.raises(JobWait) as waited:
            await run(db_session, job, runpod, storage)
        delays.append(waited.value.delay_seconds)
    with pytest.raises(ProviderPermanentError) as failed:
        await run(db_session, job, runpod, storage)

    assert delays == [30, 60, 120]
    assert runpod.runs == 0
    assert "Nothing was generated or charged" in failed.value.message


async def test_a_clip_sends_nag_and_its_seed_and_a_new_version_gets_a_new_seed(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    """M37: the clip records its seed and NAG, the worker gets exactly them, and the next
    version samples with another seed."""
    runpod = RunPod(
        run_accepted("rp-1"),
        job_status("IN_PROGRESS", job_id="rp-1"),
        job_status(
            "COMPLETED", job_id="rp-1", execution_ms=1000, output={"ok": True, "frames": 89}
        ),
    )
    nag_context = dataclasses.replace(
        runpod.context(),
        animation=dataclasses.replace(ANIMATION, nag_engines=frozenset({WAN})),
    )
    project = await narration(db_session, storage)
    expected = await estimate(db_session, project, runpod)
    locked = await get_project(db_session, project.id, for_update=True)
    (job,) = await queue_clips(
        db_session, locked, nag_context, include_existing=False, expected_cost_usd=expected
    )
    clip = await clip_of(db_session, job)
    assert clip.generation is not None
    seed = clip.generation["seed"]
    assert clip.generation["nag"]["prompt"] == WAN_NAG_PROMPT

    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    job_input = runpod.http.requests[0].body["input"]  # type: ignore[index]
    assert job_input["seed"] == seed
    assert job_input["use_nag"] is True
    assert job_input["nag_prompt"] == WAN_NAG_PROMPT
    assert "nag_prompt" not in (clip.prompt_snapshot or "")

    runpod.worker_finishes(video_bytes)
    await run(db_session, job, runpod, storage)
    assert (await clip_of(db_session, job)).status is ContentStatus.pending_approval

    locked = await get_project(db_session, project.id, for_update=True)
    (again,) = await queue_clips(
        db_session,
        locked,
        nag_context,
        include_existing=True,
        expected_cost_usd=sum(
            (item.cost_usd for item in estimate_project(locked, nag_context, scope="all")),
            Decimal(0),
        ),
    )
    regenerated = await clip_of(db_session, again)
    assert regenerated.generation is not None
    assert regenerated.generation["seed"] != seed


def test_without_nag_or_a_seed_the_worker_input_is_as_before() -> None:
    """M37: a request without them sends no new key (an old worker still accepts it)."""
    request = VideoRequest(
        first_frame=GeneratedImage(data=b"x", mime_type="image/png"),
        prompt="The lava flows.",
        negative_prompt="text",
        duration_seconds=5,
        aspect_ratio="16:9",
        resolution=VideoResolution.p720,
        exact_duration_ms=5000,
    )
    job_input = build_job_input(
        WAN, request, 5000, image_url="https://i", audio_url=None, output_put_url="https://o"
    )
    assert not {"use_nag", "nag_prompt", "nag_scale", "nag_tau", "nag_alpha", "seed"} & set(
        job_input
    )
    with_both = build_job_input(
        WAN,
        dataclasses.replace(request, seed=7, nag=VideoNag(prompt="extra person")),
        5000,
        image_url="https://i",
        audio_url=None,
        output_put_url="https://o",
    )
    assert with_both["seed"] == 7
    assert (with_both["use_nag"], with_both["nag_prompt"]) == (True, "extra person")


# --- Cancel never leads to a second /run -----------------------------------------------------


async def test_our_timeout_cancels_the_job_records_its_time_and_never_runs_again(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_QUEUE", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    await started_long_ago(db_session)
    runpod.http.add(
        httpx.Response(200, json={"id": "rp-1", "status": "CANCELLED"}),
        job_status("CANCELLED", job_id="rp-1", delay_ms=3000, execution_ms=60000),
    )

    with pytest.raises(ProviderPermanentError, match="did not finish"):
        await run(db_session, job, runpod, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    assert runpod.http.paths("/cancel/rp-1") == [f"/v2/{ENDPOINT}/cancel/rp-1"]
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    (cost,) = await costs(db_session)
    assert (cost.units["delay_ms"], cost.units["execution_ms"]) == (3000, 60000)
    assert cost.cost_usd == PRICING.compute_cost(63000)


async def test_a_cancel_runpod_does_not_answer_is_recorded_as_the_whole_wait(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    await started_long_ago(db_session)
    runpod.http.add(*[http_status(503)] * 3)

    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    (cost,) = await costs(db_session)
    assert cost.units["estimated"] is True
    assert cost.units["gpu_seconds"] >= ANIMATION.operation_timeout_seconds


async def test_a_job_that_fails_for_good_cancels_its_running_generation(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    """Crash recovery and an unexpected error on the last attempt fail the job outside the
    handler; the runner then cancels what is still running."""
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.http.add(
        httpx.Response(200, json={"id": "rp-1", "status": "CANCELLED"}),
        job_status("CANCELLED", job_id="rp-1", delay_ms=500, execution_ms=2500),
    )
    assert job.target_id is not None

    cancelled = await cancel_abandoned_operations(
        db_session,
        job.target_id,
        video_providers=runpod.providers,
        pricing=PRICING,
        reason="The clip's job failed.",
    )
    again = await cancel_abandoned_operations(
        db_session,
        job.target_id,
        video_providers=runpod.providers,
        pricing=PRICING,
        reason="The clip's job failed.",
    )

    assert (cancelled, again) == (1, 0)
    assert runpod.runs == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    (cost,) = await costs(db_session)
    assert cost.cost_usd == PRICING.compute_cost(3000)


async def test_a_job_runpod_forgot_with_its_video_saved_is_kept_at_the_estimate(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.worker_finishes(video_bytes)
    runpod.http.add(http_status(404, "not found"))

    await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    assert (await clip_of(db_session, job)).status is ContentStatus.pending_approval
    (cost,) = await costs(db_session)
    assert cost.units["estimated"] is True
    assert cost.cost_usd == await estimate_of_clip(db_session, job)


async def test_a_job_runpod_forgot_without_a_video_fails_and_is_never_run_again(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"))
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.http.add(http_status(404, "not found"))

    with pytest.raises(ProviderPermanentError, match="check the RunPod billing"):
        await run(db_session, job, runpod, storage)
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, runpod, storage)

    assert runpod.runs == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert await costs(db_session) == []


# --- A finished video that cannot be downloaded yet (2026-11-18: R2 ConnectError) --------


def completed(job_id: str = "rp-1") -> httpx.Response:
    return job_status(
        "COMPLETED",
        job_id=job_id,
        delay_ms=1200,
        execution_ms=40000,
        output={"ok": True, "frames": 89, "seconds": 5.5},
    )


def flaky_downloads(bucket: FakeObjectStorage, failures: int) -> list[str]:
    """`get` fails `failures` times as the real client does once its own retries are used
    up, then reads the bucket. Returns every key read."""
    read = bucket.get
    reads: list[str] = []

    async def get(key: str) -> bytes | None:
        reads.append(key)
        if len(reads) <= failures:
            raise ProviderTransientError(
                "Object storage network error: ConnectError", {"provider": "object_storage"}
            )
        return await read(key)

    bucket.get = get  # type: ignore[method-assign]
    return reads


async def download_pending(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> tuple[RunPod, Job, list[str]]:
    """A clip whose generation finished (COMPLETED) but whose first download failed."""
    runpod = RunPod(run_accepted("rp-1"), job_status("IN_PROGRESS", job_id="rp-1"), completed())
    reads = flaky_downloads(runpod.bucket, failures=1)
    job = await queue(db_session, await narration(db_session, storage), runpod)
    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.worker_finishes(video_bytes)
    with pytest.raises(JobWait) as waiting:
        await run(db_session, job, runpod, storage)
    assert waiting.value.delay_seconds == ANIMATION.poll_interval_seconds
    return runpod, job, reads


@pytest.mark.parametrize(
    "later_status",
    [completed, lambda: http_status(404, "not found")],
    ids=["runpod-still-knows-it", "runpod-forgot-it"],
)
async def test_a_finished_clip_whose_download_fails_is_downloaded_later_and_costed_once(
    db_session: AsyncSession,
    storage: LocalStorage,
    video_bytes: bytes,
    later_status: Callable[[], httpx.Response],
) -> None:
    runpod, job, reads = await download_pending(db_session, storage, video_bytes)

    (operation,) = await operations(db_session)
    assert operation.status is OS.running
    assert operation.finished_at is not None
    assert (await clip_of(db_session, job)).status is ContentStatus.generating
    # Recorded at once, from the times RunPod reports only for 30 minutes.
    (cost,) = await costs(db_session)
    assert (cost.units["delay_ms"], cost.units["execution_ms"]) == (1200, 40000)
    assert runpod.bucket.deleted == []

    runpod.http.add(later_status())
    await run(db_session, job, runpod, storage)

    assert len(reads) == 2
    assert runpod.runs == 1
    assert runpod.http.paths("/cancel/rp-1") == []
    assert (await clip_of(db_session, job)).status is ContentStatus.pending_approval
    assert [op.status for op in await operations(db_session)] == [OS.succeeded]
    (cost,) = await costs(db_session)
    assert cost.cost_usd == PRICING.compute_cost(41200)
    assert "estimated" not in cost.units
    assert runpod.bucket.objects == {}


async def test_a_video_waiting_for_its_download_takes_no_video_slot(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    runpod, _, _ = await download_pending(db_session, storage, video_bytes)
    runpod.http.add(run_accepted("rp-2"), job_status("IN_PROGRESS", job_id="rp-2"))
    other = await queue(db_session, await narration(db_session, storage), runpod)
    assert other.target_id is not None

    with pytest.raises(JobWait, match=f"runpod:{ENDPOINT}:rp-2:"):
        await run_clip_job(
            db_session,
            other.id,
            other.target_id,
            video_providers=runpod.providers,
            storage=storage,
            animation=replace(ANIMATION, concurrency=1),
            pricing=PRICING,
        )

    assert runpod.runs == 2


async def test_a_video_waiting_for_its_download_is_never_cancelled_or_costed_again(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    """Given up by the runner (crash recovery), or once the download window has passed."""
    runpod, job, _ = await download_pending(db_session, storage, video_bytes)
    assert job.target_id is not None

    cancelled = await cancel_abandoned_operations(
        db_session,
        job.target_id,
        video_providers=runpod.providers,
        pricing=PRICING,
        reason="The clip's job failed.",
    )

    assert cancelled == 1
    assert runpod.http.paths("/cancel/rp-1") == []
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert len(await costs(db_session)) == 1


async def test_a_video_not_downloaded_within_a_day_fails_without_a_second_cost(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    runpod, job, reads = await download_pending(db_session, storage, video_bytes)
    await db_session.execute(
        update(VideoOperation).values(
            finished_at=datetime.now(UTC) - timedelta(seconds=DOWNLOAD_RETRY_SECONDS + 60)
        )
    )
    await db_session.commit()

    with pytest.raises(ProviderPermanentError, match="generated and charged"):
        await run(db_session, job, runpod, storage)

    assert len(reads) == 1
    assert runpod.runs == 1
    assert runpod.http.paths("/cancel/rp-1") == []
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert len(await costs(db_session)) == 1


@pytest.mark.parametrize(
    ("waited_seconds", "wait"),
    [(0, 7.0), (60, 7.0), (600, 60.0), (3000, 300.0), (86400, 300.0)],
)
def test_a_download_waits_longer_the_longer_it_has_failed(waited_seconds: int, wait: float) -> None:
    assert download_wait_seconds(timedelta(seconds=waited_seconds), 7.0) == wait


async def estimate_of_clip(db_session: AsyncSession, job: Job) -> Decimal:
    clip = await clip_of(db_session, job)
    assert clip.estimated_cost_usd is not None
    return clip.estimated_cost_usd


# --- The series budget ------------------------------------------------------------------------


async def test_the_estimate_is_reserved_then_replaced_by_the_compute_time(
    db_session: AsyncSession, storage: LocalStorage, video_bytes: bytes
) -> None:
    episode = await budgeted_episode(db_session, storage, "1.00")
    assert episode.series_id is not None
    runpod = RunPod(
        run_accepted("rp-1"),
        job_status("IN_PROGRESS", job_id="rp-1"),
        job_status(
            "COMPLETED", job_id="rp-1", delay_ms=800, execution_ms=30000, output={"ok": True}
        ),
    )
    planned = await estimate(db_session, episode, runpod)
    job = await queue(db_session, episode, runpod)
    assert planned == PRICING.compute_cost(53130) > 0
    assert await reserved_by_series(db_session, episode.series_id) == planned
    await db_session.commit()
    assert await claim_next_job(db_session) is job

    with pytest.raises(JobWait):
        await run(db_session, job, runpod, storage)
    runpod.worker_finishes(video_bytes)
    await run(db_session, job, runpod, storage)
    mark_job_succeeded(job)
    await db_session.flush()

    actual = PRICING.compute_cost(30800)
    assert await spent_by_series(db_session, episode.series_id) == actual
    assert await reserved_by_series(db_session, episode.series_id) == 0


async def test_runpod_clips_past_the_series_limit_are_refused(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode = await budgeted_episode(db_session, storage, "0.01")
    runpod = RunPod()

    with pytest.raises(BudgetExceededError):
        await queue(db_session, episode, runpod)
    assert runpod.runs == 0


# --- Who may use the platform engines --------------------------------------------------------

PRODUCTION = Settings(app_env="production")


def test_the_platform_engines_are_for_allowed_roles_in_production_only() -> None:
    development = Settings(app_env="development")

    assert may_use_platform_engines(PRODUCTION, UserRole.admin)
    assert not may_use_platform_engines(PRODUCTION, UserRole.user)
    assert not may_use_platform_engines(PRODUCTION, None)
    assert may_use_platform_engines(development, UserRole.user)


async def test_queueing_a_runpod_clip_needs_an_allowed_role_not_a_gemini_key(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    runpod = RunPod()
    user = GenerationAccess.from_settings(PRODUCTION, has_key=True, role=UserRole.user)
    admin = GenerationAccess.from_settings(PRODUCTION, has_key=False, role=UserRole.admin)

    with granting(user), pytest.raises(EngineNotAllowedError) as refused:
        await queue(db_session, await narration(db_session, storage), runpod)
    assert refused.value.status_code == 403
    with granting(admin):
        job = await queue(db_session, await narration(db_session, storage), runpod)

    assert job.payload["platform_engine"] is True


async def test_choosing_lip_sync_needs_an_allowed_role(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await narration(db_session, storage)
    (scene,) = project.scenes
    user = GenerationAccess.from_settings(PRODUCTION, has_key=True, role=UserRole.user)
    admin = GenerationAccess.from_settings(PRODUCTION, has_key=False, role=UserRole.admin)

    with granting(user):
        with pytest.raises(EngineNotAllowedError):
            await _set_source(db_session, scene.id, ClipSource.lip_sync)
        await _set_source(db_session, scene.id, ClipSource.camera)
    with granting(admin):
        await _set_source(db_session, scene.id, ClipSource.lip_sync)

    refreshed = await get_project(db_session, project.id)
    assert refreshed.scenes[0].clip_source is ClipSource.lip_sync


async def _set_source(db_session: AsyncSession, scene_id: uuid.UUID, source: ClipSource) -> None:
    await update_scene(
        db_session, scene_id, narration=None, image_prompt=None, position=None, clip_source=source
    )


async def test_the_runner_checks_the_role_again_before_the_platform_pays(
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

    def platform_job(owner_id: uuid.UUID) -> Job:
        return Job(
            owner_id=owner_id, job_type=JobType.generate_clip, payload={"platform_engine": True}
        )

    with pytest.raises(JobFailed) as refused:
        await bind_owner_key(db_session, platform_job(member.id), context)
    assert refused.value.details == {"reason": "engine_not_allowed"}

    member.role = UserRole.admin
    await db_session.flush()
    bound = await bind_owner_key(db_session, platform_job(member.id), context)
    assert bound.api_key_id is None


# --- Lip-sync: the driving audio ---------------------------------------------------------------


async def _sine_mp3(seconds: float) -> bytes:
    return await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=24000:duration={seconds}",
            "-ac",
            "1",
            "-f",
            "mp3",
            "pipe:1",
        ],
        timeout_seconds=30,
    )


async def _start_lip_sync(
    db_session: AsyncSession, storage: LocalStorage, episode: Project
) -> tuple[RunPodHttpStub, FakeObjectStorage, Job]:
    """Queue the episode's lip-sync clip at its estimate and run its job up to the paid
    start (the talking head then waits)."""
    http = RunPodHttpStub(run_accepted("rp-1"), job_status("IN_QUEUE", job_id="rp-1"))
    bucket = FakeObjectStorage()
    talking_head = RunPodVideoProvider(
        VideoProviderName.runpod_talking_head,
        client=http.client(),
        storage=bucket,
        endpoint_id="talking-head-endpoint",
        capabilities=talking_head_capabilities("infinitetalk-test"),
        gpu_seconds_per_output_second=15.0,
        operation_timeout_seconds=ANIMATION.operation_timeout_seconds,
    )
    runpod = RunPod()
    runpod.providers = VideoProviders(FakeVideoProvider(video=b""), talking_head=talking_head)
    pricing = VideoPricing(
        gpu_price_usd_per_second=Decimal("0.00037"),
        gpu_seconds_per_output_second={VideoProviderName.runpod_talking_head.value: 15.0},
    )
    context = replace(
        runpod.context(), estimator=replace(runpod.context().estimator, video_pricing=pricing)
    )
    locked = await get_project(db_session, episode.id, for_update=True)
    expected = sum(
        (item.cost_usd for item in estimate_project(locked, context, scope="missing")), Decimal(0)
    )
    (job,) = await queue_clips(
        db_session, locked, context, include_existing=False, expected_cost_usd=expected
    )
    assert job.target_id is not None

    with pytest.raises(JobWait):
        await run_clip_job(
            db_session,
            job.id,
            job.target_id,
            video_providers=runpod.providers,
            storage=storage,
            animation=ANIMATION,
            pricing=pricing,
        )
    return http, bucket, job


async def test_a_lip_sync_clip_sends_only_the_shown_speakers_lines(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    """Ada is in the picture; the narrator speaks between her lines. The talking head gets
    the scene's speech at the render's offsets, the narrator replaced by silence."""
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.animation)
    scene = add_cartoon_scene(episode, [ada])
    scene.clip_source = ClipSource.lip_sync
    scene.motion_prompt = "A woman in a red coat talks and nods."
    add_image(scene, ContentStatus.approved)
    lines = [add_line(scene, ada), add_line(scene, None), add_line(scene, ada)]
    durations = [1000, 2000, 1500]
    for line, duration_ms in zip(lines, durations, strict=True):
        add_line_audio(line, ContentStatus.approved).duration_ms = duration_ms
    await save(db_session, series, episode)
    await _write_images(db_session, storage, episode)
    for line, duration_ms in zip(lines, durations, strict=True):
        audio = line.current_audio
        assert audio is not None
        audio.file_path = line_audio_path(episode.id, scene.id, line.id, 1)
        await storage.write_bytes(audio.file_path, await _sine_mp3(duration_ms / 1000))
    await db_session.flush()

    http, bucket, job = await _start_lip_sync(db_session, storage, episode)

    clip = await clip_of(db_session, job)
    speaks = [bool(entry.get("speaks")) for entry in clip.reference_snapshot[1:]]
    assert speaks == [True, False, True]
    request = http.requests[0]
    assert request.body is not None
    job_input = request.body["input"]
    assert (job_input["width"], job_input["height"]) == (832, 480)
    assert "audio_url" in job_input and "num_frames" not in job_input
    assert "Audio:" not in job_input["prompt"]
    (data,) = [value for key, value in bucket.objects.items() if key.endswith("audio.wav")]
    with wave.open(io.BytesIO(data)) as driving:
        channels, rate = driving.getnchannels(), driving.getframerate()
        frames = driving.getnframes()
        samples: array.array[int] = array.array("h", driving.readframes(frames))
    # 1000 + 550 + 2000 + 550 + 1500 ms of dialogue + 300 ms padding, in whole 25 fps frames.
    assert (channels, rate) == (1, 16000)
    assert abs(frames * 1000 // rate - 5920) <= 2

    def peak(start_ms: int, end_ms: int) -> int:
        return max(abs(sample) for sample in samples[start_ms * 16 : end_ms * 16])

    assert peak(100, 900) > 1000  # Ada
    assert peak(1100, 3500) == 0  # the narrator: silence
    assert peak(4200, 5500) > 1000  # Ada again
    assert peak(5650, 5900) == 0  # padding


def _wav_samples(data: bytes) -> "array.array[int]":
    with wave.open(io.BytesIO(data)) as track:
        assert (track.getnchannels(), track.getframerate()) == (1, 16000)
        return array.array("h", track.readframes(track.getnframes()))


def _peak(samples: "array.array[int]", start_ms: int, end_ms: int) -> int:
    return max(abs(sample) for sample in samples[start_ms * 16 : end_ms * 16])


async def _gray_pixels(data: bytes, directory: Path) -> bytes:
    path = directory / f"{uuid.uuid4().hex}.png"
    path.write_bytes(data)
    return await run_ffmpeg(
        ["-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
        timeout_seconds=30,
    )


async def test_several_characters_get_one_voice_and_mask_each(
    db_session: AsyncSession, storage: LocalStorage, tmp_path: Path
) -> None:
    """M26: Ada (left) and Bea (right) are in the picture, the narrator speaks between
    them. One paid job gets two voices, each with only its character's line at the
    render's offset, the mask of that character's grown box, and the background mask."""
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    bea = add_character(series, "Bea", "Puck")
    episode = make_episode(series, [ada, bea], ProjectStage.animation)
    scene = add_cartoon_scene(episode, [ada, bea])
    scene.clip_source = ClipSource.lip_sync
    scene.motion_prompt = "Two friends talk on a bench."
    image = add_image(scene, ContentStatus.approved)
    image.character_regions = [
        {"character_id": str(ada.id), "box": [200, 50, 900, 400], "source": "edited"},
        {"character_id": str(bea.id), "box": [200, 600, 900, 950], "source": "edited"},
    ]
    lines = [add_line(scene, ada), add_line(scene, None), add_line(scene, bea)]
    durations = [1000, 2000, 1500]
    for line, duration_ms in zip(lines, durations, strict=True):
        add_line_audio(line, ContentStatus.approved).duration_ms = duration_ms
    await save(db_session, series, episode)
    await _write_images(db_session, storage, episode)
    for line, duration_ms in zip(lines, durations, strict=True):
        audio = line.current_audio
        assert audio is not None
        audio.file_path = line_audio_path(episode.id, scene.id, line.id, 1)
        await storage.write_bytes(audio.file_path, await _sine_mp3(duration_ms / 1000))
    await db_session.flush()

    http, bucket, job = await _start_lip_sync(db_session, storage, episode)

    runs = [request for request in http.requests if request.path.endswith("/run")]
    assert len(runs) == 1
    assert runs[0].body is not None
    job_input = runs[0].body["input"]
    assert "audio_url" not in job_input
    assert [sorted(speaker) for speaker in job_input["speakers"]] == [
        ["audio_url", "mask_url"],
        ["audio_url", "mask_url"],
    ]
    assert job_input["background_mask_url"].endswith("mask-background.png?signed=get")

    def stored(suffix: str) -> bytes:
        (data,) = [value for key, value in bucket.objects.items() if key.endswith(suffix)]
        return data

    # Offsets: Ada 0-1000, the narrator 1550-3550, Bea 4100-5600; then 300 ms padding.
    ada_voice, bea_voice = (
        _wav_samples(stored("speaker-0.wav")),
        _wav_samples(stored("speaker-1.wav")),
    )
    assert abs(len(ada_voice) * 1000 // 16000 - 5920) <= 2
    assert len(bea_voice) == len(ada_voice)
    assert _peak(ada_voice, 100, 900) > 1000 and _peak(ada_voice, 1100, 5900) == 0
    assert _peak(bea_voice, 0, 4000) == 0 and _peak(bea_voice, 4200, 5500) > 1000

    # The 64 x 36 image: Ada's grown box covers x 0-27, Bea's x 36-63, both y 4-34.
    ada_mask = await _gray_pixels(stored("mask-0.png"), tmp_path)
    bea_mask = await _gray_pixels(stored("mask-1.png"), tmp_path)
    background = await _gray_pixels(stored("mask-background.png"), tmp_path)

    def pixel(mask: bytes, x: int, y: int) -> int:
        return mask[y * 64 + x]

    assert (pixel(ada_mask, 10, 20), pixel(ada_mask, 50, 20)) == (255, 0)
    assert (pixel(bea_mask, 10, 20), pixel(bea_mask, 50, 20)) == (0, 255)
    assert (pixel(background, 10, 20), pixel(background, 50, 20)) == (0, 0)
    assert (pixel(background, 31, 20), pixel(background, 10, 1)) == (255, 255)

    clip = await clip_of(db_session, job)
    regions = [item for item in clip.reference_snapshot if item.get("type") == "speaker_regions"]
    assert [voice["character_id"] for voice in regions[0]["speakers"]] == [  # type: ignore[index]
        str(ada.id),
        str(bea.id),
    ]
