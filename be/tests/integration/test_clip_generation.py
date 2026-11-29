"""The generate_clip job never pays twice (CLAUDE.md §8): every crash point, polling,
failures, the concurrency limit, and the cost ledger. A fake provider counts every paid
`start`; no call reaches RunPod."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    ContentStatus,
    MouthMotion,
    ProjectStage,
    VideoOperationStatus,
    VideoProviderName,
)
from app.db.models.asset import VideoClipAsset
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.user import User
from app.db.models.video_operation import VideoOperation
from app.errors import (
    CostChangedError,
    InvalidTransitionError,
    JobWait,
    ProviderError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.media.probe import probe_duration_ms
from app.providers.base import VideoPollResult
from app.services.animation_service import (
    MOUTH_INSTRUCTIONS,
    AnimationSettings,
    ClipContext,
    clip_continuation,
    queue_clip_continuation,
    queue_clips,
)
from app.services.project_loading import get_project
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.state_machine import set_asset_status
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, clip_segment_path, image_path
from app.workers.video_handler import run_clip_job, unknown_start_message
from tests.factories import (
    add_audio,
    add_image,
    add_scene,
    make_project,
)
from tests.fakes.providers import FAKE_VIDEO_PRICING, FakeVideoProvider, tiny_mp4, tiny_png

CS = ContentStatus
OS = VideoOperationStatus
ANIMATION = AnimationSettings(
    max_slowdown=1.15,
    max_segments=3,
    poll_interval_seconds=7,
    operation_timeout_seconds=900,
    concurrency=2,
)


@pytest.fixture(scope="session")
def video_bytes() -> bytes:
    return asyncio.run(tiny_mp4())


@pytest.fixture
def provider(video_bytes: bytes) -> FakeVideoProvider:
    return FakeVideoProvider(video=video_bytes)


def context(provider: FakeVideoProvider, animation: AnimationSettings = ANIMATION) -> ClipContext:
    return ClipContext(
        video_providers=VideoProviders.only(provider),
        estimator=CostEstimator(
            text_model=None,
            image_model=None,
            image_size="1K",
            tts_model=None,
            gemini_prices={},
            video_pricing=FAKE_VIDEO_PRICING,
        ),
        animation=animation,
        gaps=DialogueGaps(),
    )


async def animated_project(
    db_session: AsyncSession, storage: LocalStorage, *, audio_ms: int = 5000, scenes: int = 1
) -> Project:
    """A project at the Animation stage: approved images (with files), approved audio, and
    motion prompts."""
    project = make_project(ProjectStage.animation)
    for _ in range(scenes):
        scene = add_scene(project)
        scene.motion_prompt = "The lava glows and slowly flows to the right."
        add_image(scene, CS.approved)
        add_audio(scene, CS.approved).duration_ms = audio_ms
    db_session.add(project)
    await db_session.flush()
    for scene in project.scenes:
        image = scene.current_image
        assert image is not None
        image.file_path = image_path(project.id, scene.id, 1, "image/png")
        await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()
    return project


async def queue(
    db_session: AsyncSession, project: Project, provider: FakeVideoProvider, expected: str
) -> Job:
    locked = await get_project(db_session, project.id, for_update=True)
    (job, *_) = await queue_clips(
        db_session,
        locked,
        context(provider),
        include_existing=False,
        expected_cost_usd=Decimal(expected),
    )
    return job


async def run(
    db_session: AsyncSession,
    job: Job,
    provider: FakeVideoProvider,
    storage: LocalStorage,
    animation: AnimationSettings = ANIMATION,
) -> None:
    assert job.target_id is not None
    await run_clip_job(
        db_session,
        job.id,
        job.target_id,
        video_providers=VideoProviders.only(provider),
        storage=storage,
        animation=animation,
        pricing=FAKE_VIDEO_PRICING,
    )


async def operations(db_session: AsyncSession) -> list[VideoOperation]:
    return list(
        await db_session.scalars(
            select(VideoOperation)
            .order_by(VideoOperation.segment_index)
            .execution_options(populate_existing=True)
        )
    )


async def clip_of(db_session: AsyncSession, job: Job) -> VideoClipAsset:
    clip = await db_session.get(VideoClipAsset, job.target_id, populate_existing=True)
    assert clip is not None
    return clip


async def costs(db_session: AsyncSession) -> list[GenerationCost]:
    return list(await db_session.scalars(select(GenerationCost)))


# --- The happy path ---------------------------------------------------------------------------


async def test_one_segment_is_started_once_downloaded_and_sent_to_review(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage, audio_ms=5000)
    job = await queue(db_session, project, provider, "0.30")

    await run(db_session, job, provider, storage)

    clip = await clip_of(db_session, job)
    assert clip.status is CS.pending_approval
    assert clip.segment_seconds == [6]
    assert clip.file_path is not None and clip.duration_ms is not None
    assert await probe_duration_ms(storage.resolve(clip.file_path), stream="v:0") > 0
    (request,) = provider.starts
    assert (request.duration_seconds, request.first_frame.data) == (6, tiny_png(64, 36))
    assert MOUTH_INSTRUCTIONS[MouthMotion.closed] in request.prompt
    assert [(op.status, op.duration_seconds) for op in await operations(db_session)] == [
        (OS.succeeded, 6)
    ]
    (cost,) = await costs(db_session)
    assert (cost.cost_usd, cost.units["output_seconds"], cost.project_id) == (
        Decimal("0.3000"),
        6,
        project.id,
    )


async def test_segments_chain_from_the_previous_last_frame(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage, audio_ms=13000)
    job = await queue(db_session, project, provider, "0.70")

    await run(db_session, job, provider, storage)

    assert [request.duration_seconds for request in provider.starts] == [8, 6]
    first, second = provider.starts
    assert second.first_frame.mime_type == "image/png"
    assert second.first_frame.data != first.first_frame.data
    assert second.prompt.startswith("This shot continues seamlessly")
    assert (await clip_of(db_session, job)).status is CS.pending_approval
    recorded = sorted(cost.cost_usd or Decimal(0) for cost in await costs(db_session))
    assert recorded == [Decimal("0.30"), Decimal("0.40")]


# --- Crash points: never a second start -------------------------------------------------------


async def test_a_crash_after_committing_starting_is_never_started_again(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    """The row is committed as `starting`, then the process dies inside the paid call (it
    may or may not have reached RunPod)."""
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.start_error = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await run(db_session, job, provider, storage)
    assert [op.status for op in await operations(db_session)] == [OS.starting]
    provider.start_error = None

    with pytest.raises(ProviderPermanentError) as unknown:
        await run(db_session, job, provider, storage)

    # The user is told it may have been billed and where to look.
    assert "may have been charged" in unknown.value.message
    assert "check the RunPod billing" in unknown.value.message

    assert len(provider.starts) == 1
    (operation,) = await operations(db_session)
    assert (operation.status, operation.error_message) == (
        OS.failed,
        unknown_start_message(VideoProviderName.runpod_wan),
    )
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, provider, storage)
    assert len(provider.starts) == 1


async def test_a_crash_after_the_name_was_stored_resumes_polling(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.poll_results = [VideoPollResult("pending")]
    with pytest.raises(JobWait):
        await run(db_session, job, provider, storage)
    (operation,) = await operations(db_session)
    assert (operation.status, operation.operation_name is not None) == (OS.running, True)

    # A restart: the same job runs again from scratch.
    await run(db_session, job, provider, storage)

    assert len(provider.starts) == 1
    assert provider.polls == [operation.operation_name, operation.operation_name]
    assert (await clip_of(db_session, job)).status is CS.pending_approval


async def test_polling_waits_without_a_second_start(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.poll_results = [VideoPollResult("pending")] * 3

    for _ in range(3):
        with pytest.raises(JobWait) as waiting:
            await run(db_session, job, provider, storage)
        assert waiting.value.delay_seconds == 7
    await run(db_session, job, provider, storage)

    assert (len(provider.starts), len(provider.polls), len(provider.downloads)) == (1, 4, 1)
    assert len(await costs(db_session)) == 1


async def test_a_crash_after_the_download_skips_the_finished_segment(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    """Segment 1 is downloaded and committed; the process dies before segment 2 starts."""
    project = await animated_project(db_session, storage, audio_ms=13000)
    job = await queue(db_session, project, provider, "0.70")
    provider.poll_results = [VideoPollResult("done"), VideoPollResult("pending")]
    with pytest.raises(JobWait):
        await run(db_session, job, provider, storage)
    assert [op.status for op in await operations(db_session)] == [OS.succeeded, OS.running]

    await run(db_session, job, provider, storage)

    assert [request.duration_seconds for request in provider.starts] == [8, 6]
    assert len(provider.downloads) == 2
    assert len(await costs(db_session)) == 2
    assert (await clip_of(db_session, job)).status is CS.pending_approval


async def test_a_crash_between_download_and_commit_downloads_again_and_pays_once(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    """The file was written but `succeeded` (and the cost) never committed."""
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.poll_results = [VideoPollResult("pending")]
    with pytest.raises(JobWait):
        await run(db_session, job, provider, storage)
    clip = await clip_of(db_session, job)
    leftover = clip_segment_path(project.id, clip.scene_id, clip.version, 0)
    await storage.write_bytes(leftover, b"half-written")

    await run(db_session, job, provider, storage)

    assert len(provider.starts) == 1
    assert len(await costs(db_session)) == 1
    assert await storage.read_bytes(leftover) == provider.video


async def test_the_same_segment_cannot_be_recorded_twice(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    await run(db_session, job, provider, storage)
    clip = await clip_of(db_session, job)

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                VideoOperation(
                    clip_asset_id=clip.id, segment_index=0, job_id=job.id, duration_seconds=6
                )
            )
            await db_session.flush()


# --- Failures ----------------------------------------------------------------------------------


async def test_a_failed_generation_fails_the_clip_and_is_not_retried(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.poll_results = [VideoPollResult("failed", "The worker filtered the video: unsafe.")]

    with pytest.raises(ProviderPermanentError, match="filtered"):
        await run(db_session, job, provider, storage)
    with pytest.raises(ProviderPermanentError, match="filtered"):
        await run(db_session, job, provider, storage)

    assert len(provider.starts) == 1
    assert [op.status for op in await operations(db_session)] == [OS.failed]
    assert await costs(db_session) == []


@pytest.mark.parametrize(
    "error",
    [
        ProviderTransientError("RunPod network error: timed out"),
        ProviderTransientError("RunPod HTTP 503: unavailable", {"status_code": 503}),
        ProviderTransientError("RunPod HTTP 408: timeout", {"status_code": 408}),
        ProviderPermanentError("RunPod call failed: odd answer"),
    ],
)
async def test_a_start_with_an_unknown_outcome_warns_about_charges_and_never_retries(
    db_session: AsyncSession,
    storage: LocalStorage,
    provider: FakeVideoProvider,
    error: ProviderError,
) -> None:
    """A timeout, a 5xx, or an error without a status: the paid generation may have
    started, so the user is told to check billing, and it is never started again."""
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.start_error = error

    with pytest.raises(ProviderPermanentError) as failed:
        await run(db_session, job, provider, storage)
    provider.start_error = None
    with pytest.raises(ProviderPermanentError, match="may have started anyway and been charged"):
        await run(db_session, job, provider, storage)

    assert "check the RunPod billing" in failed.value.message
    assert failed.value.details["is_rejected"] is False
    (operation,) = await operations(db_session)
    assert operation.status is OS.failed
    assert len(provider.starts) == 1


@pytest.mark.parametrize("status_code", [400, 403, 404, 429])
async def test_a_start_rejected_with_4xx_generated_nothing_and_says_so(
    db_session: AsyncSession,
    storage: LocalStorage,
    provider: FakeVideoProvider,
    status_code: int,
) -> None:
    """RunPod answered 4xx: nothing was generated or charged, so no billing warning."""
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.start_error = ProviderPermanentError(
        f"RunPod HTTP {status_code}: the input is not accepted.",
        {"provider": "runpod", "status_code": status_code},
    )

    with pytest.raises(ProviderPermanentError) as rejected:
        await run(db_session, job, provider, storage)

    message = rejected.value.message
    assert message.startswith("RunPod rejected the request: RunPod HTTP")
    assert "the input is not accepted" in message
    assert "Nothing was generated or charged" in message
    assert "may have" not in message and "billing" not in message
    assert rejected.value.details["is_rejected"] is True
    (operation,) = await operations(db_session)
    assert (operation.status, operation.error_message) == (OS.failed, message)
    assert await costs(db_session) == []
    assert len(provider.starts) == 1


async def test_a_video_that_cannot_be_downloaded_is_still_paid_for(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.download_error = ProviderPermanentError("Gemini HTTP 404: expired")

    with pytest.raises(ProviderPermanentError, match="expired"):
        await run(db_session, job, provider, storage)

    (operation,) = await operations(db_session)
    assert operation.status is OS.failed
    assert [cost.cost_usd for cost in await costs(db_session)] == [Decimal("0.3000")]


async def test_an_operation_running_too_long_fails(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.poll_results = [VideoPollResult("pending")]
    with pytest.raises(JobWait):
        await run(db_session, job, provider, storage)
    (operation,) = await operations(db_session)
    operation.started_at = datetime.now(UTC) - timedelta(hours=2)
    await db_session.flush()

    with pytest.raises(ProviderPermanentError, match="did not finish"):
        await run(db_session, job, provider, storage)

    assert len(provider.starts) == 1


async def test_a_clip_queued_for_another_provider_fails(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    provider.provider_name = VideoProviderName.placeholder

    with pytest.raises(ProviderPermanentError, match="regenerate"):
        await run(db_session, job, provider, storage)

    assert provider.starts == []


async def test_a_finished_clip_is_left_alone(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage)
    job = await queue(db_session, project, provider, "0.30")
    await run(db_session, job, provider, storage)

    await run(db_session, job, provider, storage)

    assert len(provider.starts) == 1


# --- Concurrency ------------------------------------------------------------------------------


async def test_no_start_while_every_slot_is_busy(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage, scenes=3)
    jobs = list(
        await queue_clips(
            db_session,
            await get_project(db_session, project.id, for_update=True),
            context(provider),
            include_existing=False,
            expected_cost_usd=Decimal("0.90"),
        )
    )
    provider.poll_results = [VideoPollResult("pending")] * 2
    for job in jobs[:2]:
        with pytest.raises(JobWait):
            await run(db_session, job, provider, storage)

    with pytest.raises(JobWait, match="every video slot is busy"):
        await run(db_session, jobs[2], provider, storage)

    assert len(provider.starts) == 2
    assert len(await operations(db_session)) == 2


async def test_no_start_while_the_engines_own_slots_are_busy(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    """M35a: the overall limit has room, but the engine's endpoint has no free worker."""
    animation = AnimationSettings(
        poll_interval_seconds=7,
        concurrency=5,
        engine_concurrency={provider.provider_name: 2},
    )
    project = await animated_project(db_session, storage, scenes=3)
    jobs = list(
        await queue_clips(
            db_session,
            await get_project(db_session, project.id, for_update=True),
            context(provider, animation),
            include_existing=False,
            expected_cost_usd=Decimal("0.90"),
        )
    )
    provider.poll_results = [VideoPollResult("pending")] * 2
    for job in jobs[:2]:
        with pytest.raises(JobWait):
            await run(db_session, job, provider, storage, animation)

    with pytest.raises(JobWait, match=f"every {provider.provider_name.value} slot is busy"):
        await run(db_session, jobs[2], provider, storage, animation)

    assert len(provider.starts) == 2
    assert len(await operations(db_session)) == 2


async def test_no_start_while_the_owners_own_slots_are_busy(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    """M38 (M23): the server and the engine have room, but the user has their two
    operations running."""
    animation = AnimationSettings(poll_interval_seconds=7, concurrency=5, user_concurrency=2)
    project = await animated_project(db_session, storage, scenes=3)
    # M42: the owner (an admin) would get the top plan's slots; two of their own here.
    await db_session.execute(
        update(User).where(User.id == project.owner_id).values(video_concurrency=2)
    )
    await db_session.commit()
    jobs = list(
        await queue_clips(
            db_session,
            await get_project(db_session, project.id, for_update=True),
            context(provider, animation),
            include_existing=False,
            expected_cost_usd=Decimal("0.90"),
        )
    )
    provider.poll_results = [VideoPollResult("pending")] * 2
    for job in jobs[:2]:
        with pytest.raises(JobWait):
            await run(db_session, job, provider, storage, animation)

    with pytest.raises(JobWait, match="the user's video slots are busy"):
        await run(db_session, jobs[2], provider, storage, animation)

    assert len(provider.starts) == 2


# --- Continue: keep the paid segments, make only the rest ----------------------------------------


async def _failed_after_first_segment(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> tuple[Project, Job]:
    """A two-segment clip (8 s + 6 s) whose second segment failed: the first is paid."""
    project = await animated_project(db_session, storage, audio_ms=13000)
    job = await queue(db_session, project, provider, "0.70")
    provider.poll_results = [
        VideoPollResult("done"),
        VideoPollResult("failed", "This model is currently experiencing high demand."),
    ]
    with pytest.raises(ProviderPermanentError, match="high demand"):
        await run(db_session, job, provider, storage)
    locked = await get_project(db_session, project.id, for_update=True)
    clip = await clip_of(db_session, job)
    set_asset_status(locked, clip, CS.failed)
    await db_session.commit()
    return project, job


async def test_continue_keeps_the_paid_segment_and_makes_only_the_rest(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project, job = await _failed_after_first_segment(db_session, storage, provider)
    failed = await clip_of(db_session, job)
    locked = await get_project(db_session, project.id, for_update=True)
    scene = locked.scenes[0]

    continuation = await clip_continuation(db_session, locked, scene, failed, context(provider))
    assert (len(continuation.finished), continuation.total_segments) == (1, 2)
    assert (continuation.remaining_seconds, continuation.cost_usd) == (6, Decimal("0.30"))
    assert continuation.problem is None

    starts_before = len(provider.starts)
    next_job = await queue_clip_continuation(
        db_session,
        locked,
        scene,
        failed,
        context(provider),
        expected_cost_usd=Decimal("0.30"),
        storage=storage,
    )
    await run(db_session, next_job, provider, storage)

    # Only the missing segment was generated (and paid), from the kept segment's last frame.
    (request,) = provider.starts[starts_before:]
    assert request.duration_seconds == 6
    assert request.first_frame.mime_type == "image/png"
    continued = await clip_of(db_session, next_job)
    assert (continued.version, continued.status) == (2, CS.pending_approval)
    assert continued.estimated_cost_usd == Decimal("0.30")
    kept = [op for op in await operations(db_session) if op.clip_asset_id == continued.id]
    assert [(op.segment_index, op.status, op.operation_name is None) for op in kept] == [
        (0, OS.succeeded, True),
        (1, OS.succeeded, False),
    ]
    assert kept[0].file_path == clip_segment_path(project.id, scene.id, 2, 0)
    assert storage.resolve(kept[0].file_path).exists()
    recorded = sorted(cost.cost_usd or Decimal(0) for cost in await costs(db_session))
    assert recorded == [Decimal("0.30"), Decimal("0.40")]


async def test_continue_needs_a_finished_segment_and_the_same_image(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project = await animated_project(db_session, storage, audio_ms=13000)
    job = await queue(db_session, project, provider, "0.70")
    provider.poll_results = [VideoPollResult("failed", "high demand")]
    with pytest.raises(ProviderPermanentError):
        await run(db_session, job, provider, storage)
    locked = await get_project(db_session, project.id, for_update=True)
    clip = await clip_of(db_session, job)
    set_asset_status(locked, clip, CS.failed)
    await db_session.commit()
    locked = await get_project(db_session, project.id, for_update=True)
    scene = locked.scenes[0]

    nothing = await clip_continuation(db_session, locked, scene, clip, context(provider))
    assert nothing.problem == "nothing_finished"
    with pytest.raises(InvalidTransitionError, match="cannot be continued"):
        await queue_clip_continuation(
            db_session,
            locked,
            scene,
            clip,
            context(provider),
            expected_cost_usd=Decimal("0.70"),
            storage=storage,
        )


async def test_continue_checks_the_image_and_the_price_seen(
    db_session: AsyncSession, storage: LocalStorage, provider: FakeVideoProvider
) -> None:
    project, job = await _failed_after_first_segment(db_session, storage, provider)
    failed = await clip_of(db_session, job)
    locked = await get_project(db_session, project.id, for_update=True)
    scene = locked.scenes[0]

    with pytest.raises(CostChangedError):
        await queue_clip_continuation(
            db_session,
            locked,
            scene,
            failed,
            context(provider),
            expected_cost_usd=Decimal("0.70"),
            storage=storage,
        )

    failed.reference_snapshot = [{"type": "scene_image", "id": str(uuid.uuid4())}]
    changed = await clip_continuation(db_session, locked, scene, failed, context(provider))
    assert changed.problem == "image_changed"
