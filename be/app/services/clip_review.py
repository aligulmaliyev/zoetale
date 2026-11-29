"""M33 Q5: the check of every generated clip (`plans/milestones/M33/M33-decisions.md` 14).

The clip job queues a `review_clip` job in the transaction that sends a generated clip
(Wan, lip-sync, placeholder; not camera moves or uploads) to review: reserved, skipped
past the series budget. The check takes CLIP_REVIEW_FRAMES frames spread over the clip
(ffmpeg, no lock held), sends them with the start image and the motion prompt, and stores
the issues with the frame each is seen in on the clip version. It never changes the clip's
status and **never starts a clip** by itself: the card offers "Regenerate" (with its price)
and "Fix the motion prompt" (`queue_motion_prompts(fix_issues=True)`).

M37 (`plans/milestones/M37/M37-decisions.md` 9-11):
- Frames are taken every 0.5 s from 0 up to the scene's cut point (where the render cuts
  the clip), so nothing after the cut can raise an issue.
- The model counts the people in each frame. A later frame with more people than frame 0
  is an `intruder` (always major), unless the motion asked for someone to enter.
- In quality mode alone, an intruder may queue the one automatic repair
  (`clip_repair.queue_auto_repair`, reserved like any clip, once per version).
"""

import asyncio
import logging
import uuid
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobType
from app.db.models.asset import ImageAsset, VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import BudgetExceededError
from app.media.clip_frames import build_review_frame_arguments, check_frame_seconds
from app.media.ffmpeg import run_ffmpeg
from app.providers.base import (
    CLIP_REVIEW_FRAMES,
    CLIP_REVIEW_STEP_SECONDS,
    ClipFrame,
    ClipReview,
    ClipReviewScene,
    GeneratedImage,
    TextProvider,
)
from app.services.animation_service import AnimationSettings, ClipContext, characters_shown
from app.services.character_service import read_image
from app.services.clip_repair import (
    INTRUDER,
    can_use_clean_part,
    intruder_frame,
    queue_auto_repair,
)
from app.services.job_service import create_job
from app.services.project_loading import get_project, get_scene
from app.services.spending import CostEstimator, check_budget, clip_review_estimate, reserve
from app.storage.local import LocalStorage, clip_review_frame_path, scratch_file

logger = logging.getLogger(__name__)

_FRAME_TIMEOUT_SECONDS = 60
_SEVERITY_ORDER = {"major": 0, "minor": 1}


async def queue_clip_review(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    *,
    estimator: CostEstimator,
) -> Job | None:
    """Called by the clip job when a generated clip goes to review (the caller commits):
    queue its check, or record that the budget did not allow it."""
    try:
        await check_budget(
            session, project.series, clip_review_estimate(estimator), owner_id=project.owner_id
        )
    except BudgetExceededError as error:
        logger.info("Clip %s not checked: %s", clip.id, error.message)
        clip.review = {"skipped": "budget"}
        return None
    job = create_job(
        session,
        project,
        JobType.review_clip,
        target_id=clip.id,
        payload={"scene_id": str(scene.id)},
    )
    await reserve(session, project.series, [job], estimator)
    clip.review = {"job_id": str(job.id)}
    return job


def _start_image_id(clip: VideoClipAsset) -> uuid.UUID | None:
    value = next(
        (item["id"] for item in clip.reference_snapshot if item.get("type") == "scene_image"),
        None,
    )
    return uuid.UUID(str(value)) if value else None


async def review_clip(
    session: AsyncSession,
    job: Job,
    *,
    text_provider: TextProvider,
    storage: LocalStorage,
    repair_context: ClipContext | None = None,
) -> None:
    """The `review_clip` job: frames, one multimodal call, the issues stored on the clip
    version. Does nothing for a clip that is gone, has no file, or was checked already."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    clip = await session.get(VideoClipAsset, job.target_id, populate_existing=True)
    if clip is None or clip.file_path is None or "issues" in (clip.review or {}):
        return
    project, scene = await get_scene(session, clip.scene_id)
    image_id = _start_image_id(clip)
    image = await session.get(ImageAsset, image_id) if image_id else None
    if image is None or image.file_path is None:
        logger.info("Clip %s not checked: its start image is gone.", clip.id)
        return
    request_scene = (
        project.id,
        scene.id,
        clip.version,
        clip.file_path,
        clip.duration_ms or 0,
        # M37: where the render cuts the clip (the scene it was made for).
        min(clip.duration_ms or 0, clip.target_duration_ms),
        image.file_path,
        clip.prompt_snapshot or scene.motion_prompt,
        characters_shown(project, scene),
    )
    await session.commit()

    (
        project_id,
        scene_id,
        version,
        clip_file,
        duration_ms,
        cut_ms,
        image_file,
        motion,
        characters,
    ) = request_scene
    # The check's own folder, emptied first: a rerun after a crash starts again (it holds
    # no frame a stored review refers to: the clip has no issues yet).
    first = clip_review_frame_path(project_id, scene_id, version, 0)
    await storage.remove_dir(str(PurePosixPath(first).parent))
    frames: list[tuple[float, str]] = []
    frame_bytes: dict[str, bytes] = {}
    times = check_frame_seconds(
        duration_ms,
        cut_ms,
        step_seconds=CLIP_REVIEW_STEP_SECONDS,
        max_frames=CLIP_REVIEW_FRAMES,
    )
    async with storage.job_workspace() as work:
        clip_input = storage.media_input(clip_file)
        for index, seconds in enumerate(times):
            path = clip_review_frame_path(project_id, scene_id, version, index)
            output = scratch_file(work, path)
            await run_ffmpeg(
                build_review_frame_arguments(
                    video_path=clip_input, seconds=seconds, output_path=output
                ),
                timeout_seconds=_FRAME_TIMEOUT_SECONDS,
            )
            frame_bytes[path] = await asyncio.to_thread(output.read_bytes)
            await storage.move_into_place(output, path)
            frames.append((seconds, path))
    review = await text_provider.review_clip(
        scene=ClipReviewScene(
            image=await read_image(storage, image_file),
            motion_prompt=motion,
            frames=[
                ClipFrame(
                    seconds=seconds,
                    image=GeneratedImage(data=frame_bytes[path], mime_type="image/jpeg"),
                )
                for seconds, path in frames
            ],
            characters=characters,
        )
    )

    project = await get_project(session, project_id, for_update=True)
    clip = await session.get(VideoClipAsset, job.target_id, populate_existing=True)
    if clip is None:
        return
    clip.review = stored_review(job, review, frames, cut_ms)
    max_slowdown = (
        repair_context.animation if repair_context else AnimationSettings()
    ).max_slowdown
    if can_use_clean_part(clip, max_slowdown):
        clip.review = {**clip.review, "can_use_clean_part": True}
    result: dict[str, Any] = {"issue_count": len(clip.review["issues"])}
    shown = next((item for item in project.scenes if item.id == scene_id), None)
    if repair_context is not None and shown is not None:
        repair = await queue_auto_repair(session, project, shown, clip, repair_context)
        if repair is not None:
            result["auto_repair"] = repair
    job.result = result


def stored_review(
    job: Job, review: ClipReview, frames: list[tuple[float, str]], cut_ms: int
) -> dict[str, Any]:
    """What the check found, as the clip version keeps it (pure). An `intruder` is always
    major; one is added at the first frame with more people than frame 0 when the model
    named none there. `clean_ms` is the last frame before it."""
    last = len(frames) - 1
    issues: list[dict[str, Any]] = [
        {
            "code": issue.code,
            "detail": issue.detail,
            "severity": "major" if issue.code == INTRUDER else issue.severity,
            "frame": min(issue.frame, last),
            "seconds": frames[min(issue.frame, last)][0],
        }
        for issue in review.issues
    ]
    counts = list(review.people_counts[: len(frames)])
    found = intruder_frame(
        counts,
        [issue["frame"] for issue in issues if issue["code"] == INTRUDER],
        is_entrance_asked=review.is_entrance_asked,
    )
    stored: dict[str, Any] = {
        "job_id": str(job.id),
        "frames": [{"seconds": seconds, "file_path": path} for seconds, path in frames],
        "cut_ms": cut_ms,
        "people_counts": counts,
    }
    if found is not None:
        if not any(issue["code"] == INTRUDER and issue["frame"] == found for issue in issues):
            before = counts[0] if counts else 0
            after = counts[found] if found < len(counts) else before + 1
            issues.append(
                {
                    "code": INTRUDER,
                    "detail": (
                        f"Someone who is not in the first frame appears (people seen: "
                        f"{before} at the start, {after} here)."
                    ),
                    "severity": "major",
                    "frame": found,
                    "seconds": frames[found][0],
                }
            )
        stored["intruder_frame"] = found
        stored["intruder_seconds"] = frames[found][0]
        stored["clean_ms"] = int(frames[found - 1][0] * 1000) if found > 0 else 0
    stored["issues"] = sorted(issues, key=lambda item: _SEVERITY_ORDER[item["severity"]])
    return stored
