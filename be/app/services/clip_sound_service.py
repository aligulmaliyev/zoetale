"""A clip's generated sound (M31, `plans/milestones/M31/M31-decisions.md`): made by
`AMBIENCE_PROVIDER`
(MMAudio on the platform's RunPod endpoint from the finished clip, M31b ElevenLabs Sound
Effects from the scene's sound description, or the free placeholder), stored as the clip
version's ambience.

A `generate_ambience` job is queued on demand ("Generate sound", with the price the user
saw) or by itself after a RunPod clip of a scene that keeps its ambience (best effort:
skipped past the budget). It never changes the clip's video, status, or approval; when the
clip is current and its scene keeps its ambience, the render goes to draft.
"""

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType
from app.db.models.asset import VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import (
    BudgetExceededError,
    CostChangedError,
    EngineNotAllowedError,
    InvalidTransitionError,
    NotFoundError,
)
from app.providers.base import AmbienceProvider
from app.services.ambience_service import load_clip
from app.services.animation_service import ClipContext, automatic_sound
from app.services.generation_access import PLATFORM_ENGINE_NOT_ALLOWED_REASON, current_access
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.spending import check_budget
from app.services.state_machine import check_scenes_can_change
from app.services.video_pricing import VideoPricing
from app.services.video_providers import (
    VideoProviders,
    ambience_max_clip_ms,
    ambience_needs_prompt,
    is_platform_ambience,
    unavailable_reason,
)

logger = logging.getLogger(__name__)

_COST_TOLERANCE = Decimal("0.005")

type SoundProblem = Literal[
    "engine_not_configured",
    "engine_not_allowed",
    "not_finished",
    "generating",
    "too_long",
    "no_prompt",
    "scenes_locked",
]


@dataclass(frozen=True)
class SoundOffer:
    """What "Generate sound" would do for a clip: who makes it, for how much, why it
    cannot (None: it can), and the clip's latest sound job (its status or failure)."""

    provider: AmbienceProvider | None
    cost_usd: Decimal
    problem: SoundProblem | None
    latest_job: Job | None


async def latest_sound_job(session: AsyncSession, clip_id: uuid.UUID) -> Job | None:
    return await session.scalar(
        select(Job)
        .where(Job.job_type == JobType.generate_ambience, Job.target_id == clip_id)
        .order_by(Job.created_at.desc())
        .limit(1)
    )


def _problem(
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    provider: AmbienceProvider | None,
    latest_job: Job | None,
) -> SoundProblem | None:
    if provider is None or unavailable_reason(provider) is not None:
        return "engine_not_configured"
    access = current_access()
    if (
        is_platform_ambience(provider.name)
        and access is not None
        and not access.may_use_platform_engines
    ):
        return "engine_not_allowed"
    if (
        not clip.is_current
        or clip.file_path is None
        or clip.duration_ms is None
        or clip.status in (ContentStatus.generating, ContentStatus.failed)
    ):
        return "not_finished"
    if clip.duration_ms > ambience_max_clip_ms(provider.name):
        return "too_long"
    if ambience_needs_prompt(provider.name) and not scene.ambience_prompt.strip():
        return "no_prompt"
    if latest_job is not None and latest_job.status in ACTIVE_JOB_STATUSES:
        return "generating"
    try:
        check_scenes_can_change(project)
    except InvalidTransitionError:
        return "scenes_locked"
    return None


async def _offer(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    video_providers: VideoProviders,
    context: ClipContext,
) -> SoundOffer:
    provider = video_providers.ambience()
    latest_job = await latest_sound_job(session, clip.id)
    cost = (
        context.estimator.ambience(provider=provider.name, output_ms=clip.duration_ms or 0)
        if provider is not None
        else Decimal(0)
    )
    return SoundOffer(
        provider=provider,
        cost_usd=cost,
        problem=_problem(project, scene, clip, provider, latest_job),
        latest_job=latest_job,
    )


async def _scene_clip(
    session: AsyncSession, scene_id: uuid.UUID, clip_id: uuid.UUID, *, for_update: bool
) -> tuple[Project, Scene, VideoClipAsset]:
    project, scene, clip = await load_clip(session, clip_id, for_update=for_update)
    if scene.id != scene_id:
        raise NotFoundError("Clip not found.", {"clip_id": str(clip_id)})
    return project, scene, clip


async def sound_offer(
    session: AsyncSession, scene_id: uuid.UUID, clip_id: uuid.UUID, context: ClipContext
) -> SoundOffer:
    """The price of a sound for this clip version and why it cannot be made (404 for
    another scene's or user's clip)."""
    project, scene, clip = await _scene_clip(session, scene_id, clip_id, for_update=False)
    return await _offer(session, project, scene, clip, context.video_providers, context)


def _sound_job(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    provider: AmbienceProvider,
    cost: Decimal,
    *,
    is_automatic: bool,
) -> Job:
    job = create_job(
        session,
        project,
        JobType.generate_ambience,
        target_id=clip.id,
        payload={
            "scene_id": str(scene.id),
            "version": clip.version,
            "provider": provider.name.value,
            "prompt": scene.ambience_prompt,
            "is_automatic": is_automatic,
        },
        platform_engine=is_platform_ambience(provider.name),
    )
    job.estimated_cost_usd = cost if cost > 0 else None
    return job


async def queue_sound(
    session: AsyncSession,
    scene_id: uuid.UUID,
    clip_id: uuid.UUID,
    context: ClipContext,
    *,
    expected_cost_usd: Decimal,
) -> Job:
    """ "Generate sound" for a finished current clip; commits. 409 while the scenes cannot
    change (render generating, completed episode), for a clip that is not finished or too
    long, while a sound job of the clip runs, and when the server makes no sounds
    (`engine_not_configured`); 403 `engine_not_allowed` for a role that may not use the
    platform's engine; `cost_changed` and `budget_exceeded` as for any paid work."""
    project, scene, clip = await _scene_clip(session, scene_id, clip_id, for_update=True)
    check_scenes_can_change(project)
    offer = await _offer(session, project, scene, clip, context.video_providers, context)
    details = {"clip_id": str(clip.id), "reason": offer.problem}
    match offer.problem:
        case None:
            pass
        case "engine_not_allowed":
            raise EngineNotAllowedError(PLATFORM_ENGINE_NOT_ALLOWED_REASON, details)
        case "engine_not_configured":
            reason = unavailable_reason(offer.provider) if offer.provider else None
            raise InvalidTransitionError(
                f"This server makes no clip sounds{f': {reason}' if reason else '.'}", details
            )
        case "not_finished":
            raise InvalidTransitionError(
                "Only the scene's finished current clip can get a sound.", details
            )
        case "too_long":
            limit_s = ambience_max_clip_ms(offer.provider.name) // 1000 if offer.provider else 0
            raise InvalidTransitionError(
                f"A sound is made for clips of at most {limit_s} s.", details
            )
        case "no_prompt":
            raise InvalidTransitionError(
                "The scene has no sound description yet: rewrite its motion prompt, which "
                "writes one.",
                details,
            )
        case "generating":
            raise InvalidTransitionError("The clip's sound is already being made.", details)
        case "scenes_locked":
            raise InvalidTransitionError("The scenes cannot change right now.", details)
    provider = offer.provider
    if provider is None:
        raise InvalidTransitionError("This server makes no clip sounds.", details)
    if abs(expected_cost_usd - offer.cost_usd) > _COST_TOLERANCE:
        raise CostChangedError(
            f"The sound now costs about ${offer.cost_usd:.2f}, not ${expected_cost_usd:.2f}; "
            "check the new price and try again.",
            details={
                "estimate_usd": float(offer.cost_usd),
                "expected_usd": float(expected_cost_usd),
            },
        )
    await check_budget(session, project.series, offer.cost_usd, owner_id=project.owner_id)
    job = _sound_job(session, project, scene, clip, provider, offer.cost_usd, is_automatic=False)
    await session.commit()
    return job


async def queue_automatic_sound(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    *,
    video_providers: VideoProviders,
    pricing: VideoPricing,
) -> Job | None:
    """Called by the clip job when a clip is finished (the caller commits): queue its sound
    when one follows by itself (`automatic_sound`). Best effort: skipped (logged) past the
    series' budget, for a clip too long for the engine, or (M31b, ElevenLabs) for a scene
    without a sound description; never fails the paid clip."""
    provider = automatic_sound(project, scene, clip.provider, video_providers)
    if provider is None or clip.duration_ms is None:
        return None
    if clip.duration_ms > ambience_max_clip_ms(provider.name):
        logger.info("Clip %s is too long for a generated sound; none queued", clip.id)
        return None
    if ambience_needs_prompt(provider.name) and not scene.ambience_prompt.strip():
        logger.info("Scene %s has no sound description; no sound queued", scene.id)
        return None
    cost = pricing.ambience_estimate(provider.name, output_ms=clip.duration_ms)
    try:
        await check_budget(session, project.series, cost, owner_id=project.owner_id)
    except BudgetExceededError as error:
        logger.info("No sound for clip %s: %s", clip.id, error.message)
        return None
    job = _sound_job(session, project, scene, clip, provider, cost, is_automatic=True)
    logger.info("Sound queued for clip %s (job %s, ≈ $%s)", clip.id, job.id, cost)
    return job
