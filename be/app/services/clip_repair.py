"""M37 C: what to do about a clip whose check found someone walking in
(`plans/milestones/M37/M37-decisions.md` 10-11).

The check (`clip_review.py`) records, besides its issues:
- `cut_ms`: where the render cuts the clip;
- `people_counts`: one per frame;
- `intruder_frame`, `intruder_seconds`;
- `clean_ms`: the last frame before the intruder.

Here:
- **Use the clean part** (free), offered when the clean part covers the scene within
  `VIDEO_MAX_SLOWDOWN`. A `trim_clip` job makes a new clip version from the clip's first
  `clean_ms`; the render slows it as usual. AI clips only: a lip-sync clip must last
  exactly as long as its speech.
- **Automatic repair** (quality mode only). When the clean part does not cover the scene,
  one new clip version with a new seed and NAG is queued, reserved like any clip. It runs
  at most once per checked version: the version records `auto_repair_job_id`, or
  `auto_repair_skipped` past the budget or when nothing may change. The repair's own check
  never repairs again; when it finds an intruder too, it records `fallback: "camera"`, and
  the card points to the free camera move.
"""

import logging
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, VideoProviderName
from app.db.models.asset import VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import AppError, InvalidTransitionError
from app.services.animation_service import (
    ClipContext,
    _clip_cost,
    _clip_job,
    _end_frame_of,
    _start_clip_versions,
    check_lip_sync_possible,
    check_platform_provider_available,
    is_lip_sync,
    plan_scene,
    scene_provider,
)
from app.services.asset_versions import start_new_version
from app.services.generation_access import check_can_queue
from app.services.job_service import create_job
from app.services.project_settings import effective_settings
from app.services.spending import check_budget
from app.services.state_machine import (
    check_clip_not_generating,
    check_scenes_can_change,
    check_stage_reached,
)
from app.services.video_providers import is_platform_provider

logger = logging.getLogger(__name__)

INTRUDER = "intruder"
# Clips whose length may change: AI clips (a lip-sync clip lasts exactly its speech).
TRIMMABLE_PROVIDERS = frozenset({VideoProviderName.runpod_wan, VideoProviderName.placeholder})
# Clips a repair may remake (camera moves and uploads are not generated).
REPAIRABLE_PROVIDERS = frozenset(
    {
        VideoProviderName.runpod_wan,
        VideoProviderName.runpod_talking_head,
        VideoProviderName.placeholder,
    }
)


def intruder_frame(
    people_counts: list[int], model_frames: list[int], *, is_entrance_asked: bool
) -> int | None:
    """The first frame where someone walked in (pure). It is the earliest of the frames
    the model named an `intruder` in and, unless the motion asked for someone to enter, the
    first frame that shows more people than frame 0."""
    candidates = list(model_frames)
    if not is_entrance_asked and len(people_counts) > 1:
        first = people_counts[0]
        candidates += [
            index for index, count in enumerate(people_counts) if index > 0 and count > first
        ][:1]
    return min(candidates) if candidates else None


def clean_ms(review: dict[str, Any] | None) -> int | None:
    """The clip's clean length before its intruder; None without one."""
    value = (review or {}).get("clean_ms")
    return value if isinstance(value, int) else None


def can_use_clean_part(clip: VideoClipAsset, max_slowdown: float) -> bool:
    """The clean part covers the scene the clip was made for, slowed by at most
    `max_slowdown` (pure)."""
    clean = clean_ms(clip.review)
    return (
        clean is not None
        and clean > 0
        and clip.provider in TRIMMABLE_PROVIDERS
        and clip.file_path is not None
        and clip.target_duration_ms <= clean * max_slowdown
    )


async def queue_clean_part(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    *,
    max_slowdown: float,
) -> Job:
    """ "Use the clean part": a new clip version cut from this one before its intruder
    (free); the caller commits. 409 unless the clip is the scene's current finished clip
    and its clean part covers the scene."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    check_clip_not_generating(scene)
    if scene.current_clip is None or scene.current_clip.id != clip.id:
        raise InvalidTransitionError(
            "Only the scene's current clip can be cut.",
            details={"scene_id": str(scene.id), "reason": "not_current"},
        )
    if not can_use_clean_part(clip, max_slowdown):
        raise InvalidTransitionError(
            "The part before someone walks in is too short for this scene.",
            details={"scene_id": str(scene.id), "reason": "clean_part_too_short"},
        )
    trim_ms = clean_ms(clip.review) or 0
    new_clip = await start_new_version(
        session,
        project,
        scene,
        VideoClipAsset(
            prompt_snapshot=clip.prompt_snapshot,
            reference_snapshot=list(clip.reference_snapshot),
            provider=clip.provider,
            model=clip.model,
            resolution=clip.resolution,
            segment_seconds=list(clip.segment_seconds),
            target_duration_ms=clip.target_duration_ms,
            estimated_cost_usd=Decimal(0),
            generation={
                **(clip.generation or {}),
                "trim_of": str(clip.id),
                "trim_ms": trim_ms,
            },
        ),
    )
    job = create_job(
        session,
        project,
        JobType.trim_clip,
        target_id=new_clip.id,
        payload={
            "scene_id": str(scene.id),
            "version": new_clip.version,
            "source_clip_id": str(clip.id),
            "trim_ms": trim_ms,
        },
    )
    return job


def is_repair(clip: VideoClipAsset) -> bool:
    return bool((clip.generation or {}).get("repair_of"))


async def queue_auto_repair(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    context: ClipContext,
) -> dict[str, Any] | None:
    """Quality mode's one automatic repair of a checked clip with an intruder whose clean
    part does not cover the scene (see the module docstring). Runs under the project's
    lock; the caller commits. Returns what happened, or None when no repair is due."""
    review = dict(clip.review or {})
    if review.get("intruder_frame") is None:
        return None
    if is_repair(clip):
        clip.review = {**review, "fallback": "camera"}
        return {"fallback": "camera"}
    if (
        not effective_settings(project).is_quality_mode
        or can_use_clean_part(clip, context.animation.max_slowdown)
        or "auto_repair_job_id" in review
        or "auto_repair_skipped" in review
        or clip.provider not in REPAIRABLE_PROVIDERS
        or scene.current_clip is None
        or scene.current_clip.id != clip.id
        or clip.status is not ContentStatus.pending_approval
    ):
        return None
    try:
        check_scenes_can_change(project)
        _end_frame_of(scene)
        if is_lip_sync(scene):
            check_lip_sync_possible(project, scene)
        provider = scene_provider(project, scene, context)
        check_platform_provider_available(provider)
        check_can_queue(JobType.generate_clip, platform_engine=is_platform_provider(provider.name))
        _, plan = plan_scene(project, scene, context)
        await check_budget(
            session,
            project.series,
            _clip_cost(scene, plan, context, project),
            owner_id=project.owner_id,
        )
    except AppError as error:
        skipped = "budget" if error.code == "budget_exceeded" else "blocked"
        logger.info("Clip %s not repaired automatically: %s", clip.id, error.message)
        clip.review = {**review, "auto_repair_skipped": skipped}
        return {"skipped": skipped}
    ((repair, cost),) = await _start_clip_versions(session, project, [scene], context)
    repair.generation = {**(repair.generation or {}), "repair_of": str(clip.id)}
    job = _clip_job(session, project, repair, cost)
    job.payload = {**job.payload, "is_automatic": True, "repair_of": str(clip.id)}
    await session.flush()
    # The checked version is no longer current; it keeps what was done about it.
    clip.review = {**review, "auto_repair_job_id": str(job.id)}
    logger.info(
        "Clip %s repaired automatically: new version %s ($%s)",
        clip.id,
        repair.id,
        cost,
        extra={"project_id": str(project.id), "scene_id": str(scene.id)},
    )
    return {"job_id": str(job.id)}
