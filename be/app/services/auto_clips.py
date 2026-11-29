"""M36: start a scene's clip as soon as its image and speech are approved (opt-in).

`auto_start_clips` on a series (episodes inherit it) or a narration project. An approval
that makes a scene ready (its image and all of its speech approved) queues its clip in
the same transaction, best effort: anything that would refuse a manual clip (no motion
prompt yet, lip-sync impossible, the end frame missing, the engine not set up or not
allowed, the series budget, a narration project's remaining total) skips it, logged, and
the approval goes on. Never twice for one scene version: a clip queued automatically
records the image and speech it was made for (`auto_key`), and a scene whose current clip
is being made, waiting, approved, or made from this very image is left alone.

An empty motion prompt is written first: a `generate_motion_prompts` job for the scene
with `start_clip`, which queues the clip when it saves the prompt.
"""

import logging
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import AppError, InsufficientCreditsError, InvalidInputError
from app.services import email_service
from app.services.animation_service import (
    ClipContext,
    _clip_cost,
    _clip_job,
    _end_frame_of,
    _start_clip_versions,
    check_expected_cost,
    check_lip_sync_possible,
    check_platform_provider_available,
    estimate_project,
    is_camera,
    is_lip_sync,
    plan_scene,
    scene_provider,
)
from app.services.generation_access import check_can_queue
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.project_settings import effective_settings
from app.services.spending import check_budget, reserve
from app.services.state_machine import check_scenes_can_change, speech_audio_ids
from app.services.video_providers import is_platform_provider

logger = logging.getLogger(__name__)

AUTO_KEY = "auto_key"
CLIP_JOB_TYPES = (JobType.generate_clip, JobType.make_camera_clip)


def is_ready(project: Project, scene: Scene) -> bool:
    """The scene's image and every piece of its speech are approved (with files)."""
    image = scene.current_image
    if image is None or image.status is not ContentStatus.approved or image.file_path is None:
        return False
    speech = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    return bool(speech) and all(
        audio is not None and audio.status is ContentStatus.approved for audio in speech
    )


def auto_key(project: Project, scene: Scene) -> str:
    """The image and speech a clip is made for (one automatic clip per such pair)."""
    image = scene.current_image
    speech = ",".join(str(audio_id) for audio_id in speech_audio_ids(project, scene))
    return f"{image.id if image is not None else ''}:{speech}"


def _has_clip(scene: Scene) -> bool:
    """A current clip the user is working with: being made, waiting, approved, or made
    from this very image (a draft one may be used again, item 23)."""
    clip = scene.current_clip
    if clip is None:
        return False
    if clip.status in (
        ContentStatus.generating,
        ContentStatus.pending_approval,
        ContentStatus.approved,
    ):
        return True
    image = scene.current_image
    made_from = next(
        (item.get("id") for item in clip.reference_snapshot if item.get("type") == "scene_image"),
        None,
    )
    return clip.status is ContentStatus.draft and image is not None and made_from == str(image.id)


async def _was_queued(session: AsyncSession, project: Project, key: str) -> bool:
    found = await session.scalar(
        select(Job.id)
        .where(
            Job.project_id == project.id,
            Job.job_type.in_(CLIP_JOB_TYPES),
            Job.payload[AUTO_KEY].astext == key,
        )
        .limit(1)
    )
    return found is not None


async def _motion_prompt_pending(session: AsyncSession, project: Project, scene: Scene) -> bool:
    jobs = await session.scalars(
        select(Job).where(
            Job.project_id == project.id,
            Job.job_type == JobType.generate_motion_prompts,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    return any(str(scene.id) in job.payload.get("scene_ids", []) for job in jobs)


async def start_ready_clips(
    session: AsyncSession,
    project: Project,
    scenes: Sequence[Scene],
    context: ClipContext | None,
) -> list[Job]:
    """Queue the clips (or first the motion prompts) of the given scenes that just became
    ready, when the project starts clips early. Best effort; does not commit. `project`
    must be locked."""
    if context is None or not effective_settings(project).auto_start_clips:
        return []
    jobs: list[Job] = []
    for scene in scenes:
        try:
            job = await _start_one(session, project, scene, context)
        except AppError as error:
            logger.info(
                "Automatic clip skipped for scene %s: %s",
                scene.id,
                error.message,
                extra={"project_id": str(project.id), "scene_id": str(scene.id)},
            )
            if isinstance(error, InsufficientCreditsError):
                # M50: "Your clips are paused" (one email per project per day).
                await email_service.queue_work_paused(
                    session, project, needed=int(error.details.get("needed", 0))
                )
            continue
        if job is not None:
            jobs.append(job)
    return jobs


async def _start_one(
    session: AsyncSession, project: Project, scene: Scene, context: ClipContext
) -> Job | None:
    if not is_ready(project, scene) or _has_clip(scene):
        return None
    key = auto_key(project, scene)
    if await _was_queued(session, project, key):
        return None
    check_scenes_can_change(project)
    if not is_camera(scene) and not scene.motion_prompt.strip():
        return await _queue_motion_prompt(session, project, scene, context)
    # Every check of a manual clip, before anything is changed.
    _end_frame_of(scene)
    if is_lip_sync(scene):
        check_lip_sync_possible(project, scene)
    platform = False
    if not is_camera(scene):
        provider = scene_provider(project, scene, context)
        check_platform_provider_available(provider)
        platform = is_platform_provider(provider.name)
    check_can_queue(
        JobType.make_camera_clip if is_camera(scene) else JobType.generate_clip,
        platform_engine=platform,
    )
    _, plan = plan_scene(project, scene, context)
    cost = _clip_cost(scene, plan, context, project)
    remaining = project.auto_clips_remaining_usd
    if project.series is None and remaining is not None and cost > remaining:
        logger.info(
            "Automatic clip skipped for scene %s: $%s left of the total, $%s needed",
            scene.id,
            remaining,
            cost,
            extra={"project_id": str(project.id), "scene_id": str(scene.id)},
        )
        return None
    await check_budget(session, project.series, cost, owner_id=project.owner_id)

    ((clip, clip_cost),) = await _start_clip_versions(session, project, [scene], context)
    job = _clip_job(session, project, clip, clip_cost)
    job.payload = {**job.payload, "is_automatic": True, AUTO_KEY: key}
    if project.series is None and remaining is not None:
        project.auto_clips_remaining_usd = max(remaining - clip_cost, Decimal(0))
    logger.info(
        "Automatic clip queued for scene %s ($%s)",
        scene.id,
        clip_cost,
        extra={"project_id": str(project.id), "scene_id": str(scene.id)},
    )
    return job


async def _queue_motion_prompt(
    session: AsyncSession, project: Project, scene: Scene, context: ClipContext
) -> Job | None:
    """The scene's motion prompt first; the job queues the clip once it is written."""
    if await _motion_prompt_pending(session, project, scene):
        return None
    check_can_queue(JobType.generate_motion_prompts)
    job = create_job(
        session,
        project,
        JobType.generate_motion_prompts,
        payload={
            "scene_ids": [str(scene.id)],
            "previous": {str(scene.id): scene.motion_prompt},
            "start_clip": True,
        },
    )
    try:
        await reserve(session, project.series, [job], context.estimator)
    except AppError:
        session.expunge(job)
        raise
    return job


async def set_project_auto_clips(
    session: AsyncSession,
    project: Project,
    context: ClipContext,
    *,
    is_enabled: bool,
    expected_cost_usd: Decimal | None,
) -> list[Job]:
    """Switch a narration project's early clips on or off; commits. On: `expected_cost_usd`
    must be the estimate of every scene still lacking a clip (`cost_changed` otherwise),
    which becomes the most the automatic clips may spend, and the scenes already ready get
    their clips now. 422 for an episode (its series decides). `project` must be locked."""
    if project.series is not None:
        raise InvalidInputError("An episode starts clips early when its series does.")
    if not is_enabled:
        project.auto_start_clips = False
        project.auto_clips_remaining_usd = None
        await session.commit()
        return []
    if expected_cost_usd is None:
        raise InvalidInputError("Send the price you saw (`expected_cost_usd`).")
    total = sum(
        (item.cost_usd for item in estimate_project(project, context, scope="missing")),
        Decimal(0),
    )
    check_expected_cost(expected_cost_usd, total)
    project.auto_start_clips = True
    project.auto_clips_remaining_usd = total
    jobs = await start_ready_clips(session, project, project.scenes, context)
    await session.commit()
    return jobs
