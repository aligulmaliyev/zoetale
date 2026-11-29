import asyncio
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Query, UploadFile, status

from app.api.deps import (
    ClipContextDep,
    EstimatorDep,
    GenerationAccessDep,
    SessionDep,
    SettingsDep,
    StorageDep,
)
from app.db.enums import EngineName, VideoProviderName, VideoResolution
from app.errors import InvalidInputError, InvalidTransitionError, PayloadTooLargeError
from app.providers.base import VideoProvider
from app.schemas.asset import VideoClipAssetList, VideoClipAssetRead
from app.schemas.job import JobList, JobRead
from app.schemas.regenerate import reason_of
from app.schemas.scene import SceneRead, invalidation_reads
from app.schemas.video import (
    AudioMixRead,
    AutoClipsRequest,
    ClipContinuationRead,
    ClipContinueRequest,
    ClipEstimateRead,
    ClipEtaRead,
    ClipRegenerateRequest,
    ClipsGenerateRequest,
    ClipSoundGenerateRequest,
    ClipSoundRead,
    ClipSourceOptionRead,
    MotionPromptsGenerateRequest,
    ProjectClipEtaRead,
    ProjectEstimatesRead,
    QualityPriceRead,
    SceneClipChangeRead,
    SceneClipEstimateRead,
    SceneEstimatesRead,
    SeriesEstimatesRead,
    SoundEngineRead,
    SpendingRead,
    VideoEngineRead,
    VideoPricingRead,
)
from app.services import (
    ambience_service,
    animation_service,
    auto_clips,
    clip_eta,
    clip_repair,
    clip_sound_service,
    end_frame_service,
    spending,
    stage_estimates,
)
from app.services.animation_service import ClipContext
from app.services.generation_access import GenerationAccess, check_disk_for_upload
from app.services.project_loading import get_project, get_scene, get_series
from app.services.project_settings import effective_settings
from app.services.state_machine import uses_end_frame
from app.services.video_providers import (
    is_commercial_ambience,
    is_platform_ambience,
    is_platform_provider,
    unavailable_reason,
)

projects_router = APIRouter(prefix="/projects", tags=["animation"])
scenes_router = APIRouter(prefix="/scenes", tags=["animation"])
series_router = APIRouter(prefix="/series", tags=["animation"])
pricing_router = APIRouter(prefix="/video-pricing", tags=["animation"])
mix_router = APIRouter(prefix="/audio-mix", tags=["animation"])


def _money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"))


def _engine(
    provider: VideoProvider, context: ClipContext, access: GenerationAccess
) -> VideoEngineRead:
    is_platform = is_platform_provider(provider.name)
    pricing = context.estimator.video_pricing
    capabilities = provider.capabilities(VideoResolution.p720)
    return VideoEngineRead(
        provider=provider.name,
        model=capabilities.model,
        basis="compute" if pricing.is_compute_billed(provider.name) else "free",
        price_per_second_usd=float(pricing.per_output_second(provider.name)),
        max_segment_seconds=capabilities.longest_seconds,
        is_platform=is_platform,
        is_allowed=not is_platform or access.may_use_platform_engines,
        unavailable_reason=(
            _paused(access, EngineName.runpod) or unavailable_reason(provider)
            if is_platform
            else None
        ),
    )


def _paused(access: GenerationAccess, engine: EngineName) -> str | None:
    """M43 C2: why an admin paused the engine, or None."""
    reason = access.disabled_engines.get(engine)
    return None if reason is None else f"Paused by Zoetale: {reason}"


def _sound_engine(context: ClipContext, access: GenerationAccess) -> SoundEngineRead | None:
    provider = context.video_providers.ambience()
    if provider is None:
        return None
    is_platform = is_platform_ambience(provider.name)
    pricing = context.estimator.video_pricing
    price = pricing.per_output_second(provider.name)
    basis: Literal["compute", "per_second", "free"] = (
        "compute"
        if pricing.is_ambience_compute_billed(provider.name)
        else "per_second"
        if price > 0
        else "free"
    )
    engine = EngineName.elevenlabs if "elevenlabs" in provider.name else EngineName.runpod
    reason = (_paused(access, engine) if is_platform else None) or unavailable_reason(provider)
    return SoundEngineRead(
        provider=provider.name,
        model=provider.model,
        basis=basis,
        price_per_second_usd=float(price),
        is_commercial_use_allowed=is_commercial_ambience(provider.name),
        is_platform=is_platform,
        is_allowed=not is_platform or access.may_use_platform_engines,
        unavailable_reason=reason,
        is_automatic=reason is None,
    )


@pricing_router.get("")
async def read_video_pricing(
    context: ClipContextDep, access: GenerationAccessDep
) -> VideoPricingRead:
    """The AI clip engine and the lip-sync talking head (M27: no tiers): their pricing
    basis and estimated price per second, and whether the user may use them and this
    server can call them."""
    providers = context.video_providers
    try:
        lip_sync = _engine(providers.talking_head(), context, access)
    except InvalidTransitionError:
        lip_sync = None
    return VideoPricingRead(
        ai=_engine(providers.ai(), context, access),
        lip_sync=lip_sync,
        ambience=_sound_engine(context, access),
        quality=_quality(context, providers.ai().name),
    )


def _quality(context: ClipContext, ai_provider: VideoProviderName) -> QualityPriceRead:
    price = spending.quality_price(context.estimator, ai_provider=ai_provider)
    return QualityPriceRead(
        scene_usd=float(price.scene_usd),
        extra_usd=float(price.extra_usd),
        extra_with_candidates_usd=float(price.extra_with_candidates_usd),
        extra_percent=price.percent(price.extra_usd),
        extra_with_candidates_percent=price.percent(price.extra_with_candidates_usd),
        is_free=price.extra_with_candidates_usd <= 0,
    )


@projects_router.get("/{project_id}/clips/estimate")
async def estimate_clips(
    project_id: uuid.UUID,
    session: SessionDep,
    context: ClipContextDep,
    scope: Annotated[
        Literal["missing", "all"],
        Query(description="`missing`: scenes lacking a clip; `all`: every scene."),
    ] = "missing",
) -> ClipEstimateRead:
    """The clip plan and estimated cost of each scene and in total, before queueing."""
    project = await get_project(session, project_id)
    settings = effective_settings(project)
    estimates = animation_service.estimate_project(project, context, scope=scope)
    ai = context.video_providers.ai()
    scenes = {scene.id: scene for scene in project.scenes}
    return ClipEstimateRead(
        provider=ai.name,
        resolution=settings.video_resolution,
        price_per_second_usd=float(context.estimator.video_pricing.per_output_second(ai.name)),
        scenes=[
            SceneClipEstimateRead(
                scene_id=item.scene_id,
                provider=item.provider,
                sources=[
                    ClipSourceOptionRead(
                        source=option.source,
                        provider=option.provider,
                        cost_usd=float(option.cost_usd) if option.cost_usd is not None else None,
                        problem=option.problem,
                    )
                    for option in item.sources
                ],
                needed_ms=item.needed_ms,
                segment_seconds=list(item.plan.segment_seconds) if item.plan else [],
                slowdown=round(item.plan.slowdown, 4) if item.plan else 1.0,
                cost_usd=float(item.cost_usd),
                problem=item.problem,
                ambience_cost_usd=(
                    float(item.ambience_cost_usd) if item.ambience_cost_usd is not None else None
                ),
                end_frame_cost_usd=(
                    float(
                        end_frame_service.end_frame_cost(
                            project, scenes[item.scene_id], context.estimator
                        )
                    )
                    if uses_end_frame(scenes[item.scene_id])
                    else None
                ),
            )
            for item in estimates
        ],
        total_usd=float(sum((item.cost_usd for item in estimates), Decimal(0))),
        ambience_total_usd=float(
            sum((item.ambience_cost_usd or Decimal(0) for item in estimates), Decimal(0))
        ),
    )


@projects_router.post("/{project_id}/motion-prompts/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_motion_prompts(
    project_id: uuid.UUID,
    session: SessionDep,
    estimator: EstimatorDep,
    body: MotionPromptsGenerateRequest | None = None,
) -> JobRead:
    """Queue motion prompts, written from each scene's approved image, for the scenes whose
    prompt is empty (every such scene with `include_existing`)."""
    project = await get_project(session, project_id, for_update=True)
    job = await animation_service.queue_motion_prompts(
        session,
        project,
        include_existing=body.include_existing if body else False,
        estimator=estimator,
        scene_ids=body.scene_ids if body else None,
        fix_issues=body.fix_issues if body else False,
    )
    return JobRead.model_validate(job)


@projects_router.post("/{project_id}/clips/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_clips(
    project_id: uuid.UUID,
    body: ClipsGenerateRequest,
    session: SessionDep,
    context: ClipContextDep,
) -> JobList:
    """Queue a clip per scene lacking one (every scene with `include_existing`). Paid:
    `expected_cost_usd` must be the current estimate (409 `cost_changed`), and a series'
    spending limit is enforced (409 `budget_exceeded`)."""
    project = await get_project(session, project_id, for_update=True)
    jobs = await animation_service.queue_clips(
        session,
        project,
        context,
        include_existing=body.include_existing,
        expected_cost_usd=_money(body.expected_cost_usd),
    )
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])


@projects_router.get("/{project_id}/spending")
async def read_project_spending(project_id: uuid.UUID, session: SessionDep) -> SpendingRead:
    """What the project (an episode, or a narration project) has cost so far."""
    project = await get_project(session, project_id)
    spent = await spending.spent_by_project(session, project.id)
    return SpendingRead(
        spent_usd=float(spent),
        reserved_usd=None,
        limit_usd=None,
        remaining_usd=None,
        unknown_price_kinds=await spending.unknown_price_kinds(session, project_id=project.id),
    )


@series_router.get("/{series_id}/spending")
async def read_series_spending(series_id: uuid.UUID, session: SessionDep) -> SpendingRead:
    series = await get_series(session, series_id)
    spent = await spending.spent_by_series(session, series.id)
    reserved = await spending.reserved_by_series(session, series.id)
    limit = series.spending_limit_usd
    return SpendingRead(
        spent_usd=float(spent),
        reserved_usd=float(reserved),
        limit_usd=float(limit) if limit is not None else None,
        remaining_usd=float(max(Decimal(0), limit - spent - reserved))
        if limit is not None
        else None,
        unknown_price_kinds=await spending.unknown_price_kinds(session, series_id=series.id),
    )


@scenes_router.post("/{scene_id}/clip/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_clip(
    scene_id: uuid.UUID,
    body: ClipRegenerateRequest,
    session: SessionDep,
    context: ClipContextDep,
) -> JobRead:
    """Queue a new clip version for the scene (the full price again)."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await animation_service.queue_clip_regeneration(
        session,
        project,
        scene,
        context,
        expected_cost_usd=_money(body.expected_cost_usd),
        reason=reason_of(body.reason),
    )
    return JobRead.model_validate(job)


@scenes_router.post("/{scene_id}/clip/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_clip(
    scene_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="A video (MP4, MOV, WEBM).")],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    context: ClipContextDep,
) -> JobRead:
    """Use your own video as the scene's clip (free): a new clip version, checked and
    converted by a job (it must play and last long enough for the scene). 413 when larger
    than the upload limit."""
    await get_scene(session, scene_id)
    # M49: received into an upload work dir (`tmp/jobs/upload-{uuid}/`), removed whatever
    # happens; the stored upload is published from it.
    async with storage.workspace(f"upload-{uuid.uuid4().hex}") as work:
        incoming = work / "clip-upload"
        await _receive(file, incoming, max_bytes=settings.clip_upload_max_bytes)
        project, scene = await get_scene(session, scene_id, for_update=True)
        job = await animation_service.queue_uploaded_clip(
            session, project, scene, context, incoming=incoming, storage=storage
        )
    return JobRead.model_validate(job)


_UPLOAD_CHUNK_BYTES = 1024 * 1024


async def _receive(file: UploadFile, target: Path, *, max_bytes: int) -> None:
    """Stream the upload to `target` (never all in memory); 413 past `max_bytes`."""
    check_disk_for_upload()
    received = 0
    with target.open("xb") as output:
        while chunk := await file.read(_UPLOAD_CHUNK_BYTES):
            received += len(chunk)
            if received > max_bytes:
                raise PayloadTooLargeError(
                    f"A clip upload is at most {max_bytes // (1024 * 1024)} MB.",
                    {"max_bytes": max_bytes},
                )
            await asyncio.to_thread(output.write, chunk)
    if received == 0:
        raise InvalidInputError("The uploaded file is empty.", {})


@scenes_router.post("/{scene_id}/clip/approve")
async def approve_clip(scene_id: uuid.UUID, session: SessionDep) -> SceneRead:
    await animation_service.approve_scene_clip(session, scene_id)
    _, scene = await get_scene(session, scene_id)
    return SceneRead.from_model(scene)


@scenes_router.post("/{scene_id}/end-frame/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_end_frame(
    scene_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """M33: queue a new end-frame image, an edit of the approved scene image showing the
    scene's `end_state` (the image price; `end_frame_cost_usd` in the clip estimate). 409
    while the end frame is off, the image is not approved, or the end state is empty."""
    job = await end_frame_service.queue_end_frame(session, scene_id, estimator=estimator)
    return JobRead.model_validate(job)


@scenes_router.post("/{scene_id}/end-frame/approve")
async def approve_end_frame(scene_id: uuid.UUID, session: SessionDep) -> SceneRead:
    """M33: approve the scene's current end frame (an AI clip with the end frame on needs
    it approved)."""
    _, scene = await end_frame_service.approve_end_frame(session, scene_id)
    return SceneRead.from_model(scene)


@scenes_router.get("/{scene_id}/clips")
async def list_clips(scene_id: uuid.UUID, session: SessionDep) -> VideoClipAssetList:
    """Every clip version of the scene, newest first."""
    clips = await animation_service.list_scene_clips(session, scene_id)
    return VideoClipAssetList(clips=[VideoClipAssetRead.from_model(clip) for clip in clips])


@scenes_router.post("/{scene_id}/clips/{asset_id}/restore")
async def restore_clip(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep
) -> SceneClipChangeRead:
    """Make an older clip version current again, back in review."""
    invalidations = await animation_service.restore_scene_clip(session, scene_id, asset_id)
    _, scene = await get_scene(session, scene_id)
    return SceneClipChangeRead(
        scene=SceneRead.from_model(scene), invalidations=invalidation_reads(invalidations)
    )


@scenes_router.get("/{scene_id}/clips/{asset_id}/continue")
async def read_clip_continuation(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> ClipContinuationRead:
    """Whether a failed clip can be continued: its finished segments are kept and only the
    rest is generated, for `cost_usd`."""
    clip = await animation_service.scene_clip(session, scene_id, asset_id)
    project, scene = await get_scene(session, scene_id)
    continuation = await animation_service.clip_continuation(session, project, scene, clip, context)
    return ClipContinuationRead(
        can_continue=continuation.problem is None,
        finished_segments=len(continuation.finished),
        total_segments=continuation.total_segments,
        remaining_seconds=continuation.remaining_seconds,
        cost_usd=float(continuation.cost_usd),
        problem=continuation.problem,
    )


@scenes_router.post("/{scene_id}/clips/{asset_id}/continue", status_code=status.HTTP_202_ACCEPTED)
async def continue_clip(
    scene_id: uuid.UUID,
    asset_id: uuid.UUID,
    body: ClipContinueRequest,
    session: SessionDep,
    storage: StorageDep,
    context: ClipContextDep,
) -> JobRead:
    """Queue a new clip version that keeps the failed one's finished segments and generates
    only the rest (`expected_cost_usd`: their price, as shown)."""
    clip = await animation_service.scene_clip(session, scene_id, asset_id)
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await animation_service.queue_clip_continuation(
        session,
        project,
        scene,
        clip,
        context,
        expected_cost_usd=_money(body.expected_cost_usd),
        storage=storage,
    )
    return JobRead.model_validate(job)


@scenes_router.post(
    "/{scene_id}/clips/{asset_id}/use-clean-part", status_code=status.HTTP_202_ACCEPTED
)
async def use_clean_clip_part(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> JobRead:
    """M37: a new clip version cut from this one before someone walked in (free; the render
    slows it to the scene). 409 unless its clean part covers the scene."""
    clip = await animation_service.scene_clip(session, scene_id, asset_id)
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await clip_repair.queue_clean_part(
        session, project, scene, clip, max_slowdown=context.animation.max_slowdown
    )
    await session.commit()
    return JobRead.model_validate(job)


@scenes_router.post(
    "/{scene_id}/clips/{asset_id}/ambience/restore", status_code=status.HTTP_202_ACCEPTED
)
async def restore_clip_ambience(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> JobRead:
    """Queue a free job that joins the sound of a clip's downloaded segments into its
    ambience (clips made before it was kept). 409 when it has one, its segments are gone, or
    the scene cannot change; the job fails when the segments have no sound."""
    job = await ambience_service.queue_restore_ambience(
        session, scene_id, asset_id, storage=storage
    )
    return JobRead.model_validate(job)


def _sound_read(offer: clip_sound_service.SoundOffer, *, has_ambience: bool) -> ClipSoundRead:
    return ClipSoundRead(
        provider=offer.provider.name if offer.provider is not None else None,
        cost_usd=float(offer.cost_usd),
        can_generate=offer.problem is None,
        problem=offer.problem,
        has_ambience=has_ambience,
        latest_job=JobRead.model_validate(offer.latest_job) if offer.latest_job else None,
    )


@scenes_router.get("/{scene_id}/clips/{asset_id}/ambience")
async def read_clip_sound(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> ClipSoundRead:
    """M31: whether a sound can be generated for this clip version, its price, and the
    clip's latest sound job."""
    offer = await clip_sound_service.sound_offer(session, scene_id, asset_id, context)
    clip = await animation_service.scene_clip(session, scene_id, asset_id)
    return _sound_read(offer, has_ambience=clip.ambience_path is not None)


@scenes_router.post(
    "/{scene_id}/clips/{asset_id}/ambience/generate", status_code=status.HTTP_202_ACCEPTED
)
async def generate_clip_sound(
    scene_id: uuid.UUID,
    asset_id: uuid.UUID,
    body: ClipSoundGenerateRequest,
    session: SessionDep,
    context: ClipContextDep,
) -> JobRead:
    """M31: queue the clip's sound, made from the finished clip (`expected_cost_usd`: the
    price shown). It becomes the clip's ambience; the clip itself does not change."""
    job = await clip_sound_service.queue_sound(
        session, scene_id, asset_id, context, expected_cost_usd=_money(body.expected_cost_usd)
    )
    return JobRead.model_validate(job)


@mix_router.get("")
async def read_audio_mix(settings: SettingsDep) -> AudioMixRead:
    """How the render mixes a clip's ambience under the speech; the Animation preview
    applies the same gain curve."""
    return AudioMixRead(
        ambient_level_db=settings.ambient_level_db,
        ambient_duck_db=settings.ambient_duck_db,
        ambient_duck_ramp_ms=settings.ambient_duck_ramp_ms,
    )


@projects_router.get("/{project_id}/clips/eta")
async def clips_eta(
    project_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> ProjectClipEtaRead:
    """M36: every clip of the project being made (waiting for a slot, in RunPod's queue, or
    running) with its time left, and the project's ETA (estimates)."""
    project = await get_project(session, project_id)
    eta = await clip_eta.project_eta(session, project, context)
    return ProjectClipEtaRead(
        clips=[
            ClipEtaRead(
                scene_id=item.scene_id,
                clip_id=item.clip_id,
                job_id=item.job_id,
                provider=item.provider,
                state=item.state,
                elapsed_seconds=item.elapsed_seconds,
                remaining_seconds=item.remaining_seconds,
            )
            for item in eta.clips
        ],
        eta_seconds=eta.eta_seconds,
    )


@projects_router.put("/{project_id}/auto-clips")
async def set_auto_clips(
    project_id: uuid.UUID,
    body: AutoClipsRequest,
    session: SessionDep,
    context: ClipContextDep,
) -> JobList:
    """M36, narration: start clips early (on: within the total the user saw, and the
    scenes already ready get theirs now) or not; 422 for an episode (its series decides).
    Answers the clip jobs it queued."""
    project = await get_project(session, project_id, for_update=True)
    jobs = await auto_clips.set_project_auto_clips(
        session,
        project,
        context,
        is_enabled=body.is_enabled,
        expected_cost_usd=(
            _money(body.expected_cost_usd) if body.expected_cost_usd is not None else None
        ),
    )
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])


@projects_router.get("/{project_id}/estimates")
async def read_project_estimates(
    project_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> ProjectEstimatesRead:
    """M36: what each paid button of the project costs and what every stage still costs,
    from the same estimates the reservations use."""
    project = await get_project(session, project_id)
    found = stage_estimates.project_estimates(project, context)
    return ProjectEstimatesRead(
        scenes=[
            SceneEstimatesRead(
                scene_id=item.scene_id,
                image_usd=float(item.image_usd),
                end_frame_usd=float(item.end_frame_usd) if item.end_frame_usd is not None else None,
                speech_usd=float(item.speech_usd),
                line_usd={str(line_id): float(usd) for line_id, usd in item.line_usd.items()},
            )
            for item in found.scenes
        ],
        storyboard_usd=float(found.storyboard_usd),
        voiceover_usd=float(found.voiceover_usd),
        animation_usd=float(found.animation_usd),
        total_usd=float(found.total_usd),
    )


@series_router.get("/{series_id}/estimates")
async def read_series_estimates(
    series_id: uuid.UUID, session: SessionDep, context: ClipContextDep
) -> SeriesEstimatesRead:
    """M36: the price of one character design view."""
    await get_series(session, series_id)
    return SeriesEstimatesRead(
        design_view_usd=float(stage_estimates.design_view_usd(context.estimator))
    )
