"""Where each character shown in an episode scene's image is (M26).

A lip-sync clip with several characters in the picture gives each of them their own driving
audio and routes it to their part of the frame with a mask (`media/speaker_masks.py`), so
only the character who speaks moves their lips. The masks come from boxes on the scene's
image version (`image_assets.character_regions`): detected by the text model from the image
and the shown characters' looks (`detect_character_regions`, a small paid call recorded and
budgeted like the other text calls), or drawn by the user.

Regions belong to the image version they describe: a new version starts without. They are
needed only for a lip-sync scene showing more than one character, so detection is queued by
itself only then (when its image is approved, or when it switches to lip-sync), and on
demand ("Detect again"). Changing the regions of the current image sends a lip-sync clip
made from other boxes back to draft (`regions_changed`).
"""

import logging
import uuid
from collections.abc import Sequence
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ClipSource, ContentStatus, JobType
from app.db.models.asset import ImageAsset
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import BudgetExceededError, InvalidInputError, InvalidTransitionError
from app.logging_config import log_context
from app.providers.base import (
    MAX_LIP_SYNC_SPEAKERS,
    REGION_SCALE,
    CastMember,
    DetectedRegions,
    RegionScene,
    TextProvider,
)
from app.services.character_service import read_image
from app.services.generation_access import current_access
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.project_loading import get_project, get_scene
from app.services.spending import CostEstimator, check_budget, regions_estimate, reserve
from app.services.state_machine import (
    Invalidation,
    apply_regions_change,
    check_driven_clip_not_generating,
    check_scenes_can_change,
)
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)

MAX_LIP_SYNC_CHARACTERS = MAX_LIP_SYNC_SPEAKERS
type Box = tuple[int, int, int, int]  # ymin, xmin, ymax, xmax; 0-1000
type RegionSource = Literal["detected", "edited"]


# --- Reading regions (pure) ------------------------------------------------------------------


def region_boxes(image: ImageAsset | None) -> dict[uuid.UUID, Box | None] | None:
    """Each character's box on the image (None: not visible); None when not detected."""
    if image is None or image.character_regions is None:
        return None
    boxes: dict[uuid.UUID, Box | None] = {}
    for entry in image.character_regions:
        box = entry.get("box")
        boxes[uuid.UUID(str(entry["character_id"]))] = (
            (int(box[0]), int(box[1]), int(box[2]), int(box[3])) if box else None
        )
    return boxes


def needs_regions(project: Project, scene: Scene) -> bool:
    """Lip-sync routes voices by region only with more than one character in the picture."""
    return project.is_cartoon and len(scene.character_ids) > 1


def scene_speakers(scene: Scene) -> set[uuid.UUID]:
    """The characters shown in the scene who speak at least one of its lines."""
    shown = set(scene.character_ids)
    return {line.character_id for line in scene.lines if line.character_id in shown}


def missing_speaker_regions(scene: Scene) -> list[uuid.UUID]:
    """The speaking characters shown whose box is unknown (not detected, or not visible)."""
    boxes = region_boxes(scene.current_image)
    speakers = scene_speakers(scene)
    return [
        character_id
        for character_id in scene.character_ids
        if character_id in speakers and (boxes is None or boxes.get(character_id) is None)
    ]


def speaker_tracks(scene: Scene) -> list[dict[str, Any]]:
    """The voices of a lip-sync clip with several characters, in the scene's character
    order: every shown character with a box gets one (a silent one when it does not speak,
    so its mouth stays closed); one without a box (not visible) is part of the background.
    `[{"character_id", "box"}]`."""
    boxes = region_boxes(scene.current_image) or {}
    return [
        {"character_id": str(character_id), "box": list(box)}
        for character_id in scene.character_ids
        if (box := boxes.get(character_id)) is not None
    ]


# --- Queueing detection ------------------------------------------------------------------------


# M32: the image check finds the boxes too, so a running check counts as a detection.
DETECTION_JOB_TYPES = (JobType.detect_character_regions, JobType.review_scene_image)


async def active_detection(session: AsyncSession, image: ImageAsset) -> Job | None:
    found: Job | None = await session.scalar(
        select(Job)
        .where(
            Job.job_type.in_(DETECTION_JOB_TYPES),
            Job.target_id == image.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .limit(1)
    )
    return found


def _detectable_image(project: Project, scene: Scene) -> ImageAsset:
    """The current image regions can be detected on; 409 otherwise."""
    if not project.is_cartoon:
        raise InvalidTransitionError(
            "Character regions are for episode scenes.",
            details={"scene_id": str(scene.id), "reason": "not_an_episode"},
        )
    if not scene.character_ids:
        raise InvalidTransitionError(
            "The scene shows no character.",
            details={"scene_id": str(scene.id), "reason": "no_character_shown"},
        )
    image = scene.current_image
    if image is None or image.file_path is None or image.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The scene has no finished image yet.",
            details={"scene_id": str(scene.id), "reason": "no_image"},
        )
    return image


def _detection_job(session: AsyncSession, project: Project, scene: Scene, image: ImageAsset) -> Job:
    return create_job(
        session,
        project,
        JobType.detect_character_regions,
        target_id=image.id,
        payload={
            "scene_id": str(scene.id),
            "character_ids": [str(character_id) for character_id in scene.character_ids],
            # What the image had when queued: an edit meanwhile is never overwritten.
            "previous": image.character_regions,
        },
    )


async def queue_detection(
    session: AsyncSession, project: Project, scene: Scene, estimator: CostEstimator
) -> Job:
    """ "Detect again": a new detection of the current image's regions; commits. 409 for a
    narration scene, a scene without characters or a finished image, while a detection of
    the image is queued or running, while its lip-sync clip or the render is generating,
    and past the spending limit; `api_key_required` without a key. `project` must be
    locked."""
    check_scenes_can_change(project)
    image = _detectable_image(project, scene)
    check_driven_clip_not_generating(scene)
    if await active_detection(session, image) is not None:
        raise InvalidTransitionError(
            "The characters of this image are already being found.",
            details={"scene_id": str(scene.id), "reason": "already_detecting"},
        )
    job = _detection_job(session, project, scene, image)
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


async def queue_detection_if_needed(
    session: AsyncSession, project: Project, scene: Scene, estimator: CostEstimator
) -> Job | None:
    """Queue a detection by itself when a lip-sync scene with several characters has an
    approved image without regions (the caller commits). Best effort: never refuses the
    change that triggered it; without the user's key, or past the spending limit, nothing
    is queued and the clip card offers "Detect" (which then says why)."""
    image = scene.current_image
    if (
        scene.clip_source is not ClipSource.lip_sync
        or not needs_regions(project, scene)
        or image is None
        or image.status is not ContentStatus.approved
        or image.file_path is None
        or image.character_regions is not None
        or await active_detection(session, image) is not None
    ):
        return None
    access = current_access()
    if access is not None and (
        access.job_needs_key(JobType.detect_character_regions) and not access.has_key
    ):
        return None
    try:
        await check_budget(
            session, project.series, regions_estimate(estimator), owner_id=project.owner_id
        )
    except BudgetExceededError:
        return None
    job = _detection_job(session, project, scene, image)
    await reserve(session, project.series, [job], estimator)
    return job


# --- The detect_character_regions job --------------------------------------------------------


async def detect_regions(
    session: AsyncSession, job: Job, *, text_provider: TextProvider, storage: LocalStorage
) -> None:
    """Find the shown characters on the image version (read first, no lock held during the
    call), then save the boxes unless the image's regions changed meanwhile, the scene's
    lip-sync clip is generating, or the image is gone. A change of the current image's
    regions sends a lip-sync clip made from other boxes back to draft."""
    if job.project_id is None or job.target_id is None:
        raise ValueError(f"Job {job.id} has no project or image.")
    project = await get_project(session, job.project_id)
    image = await session.get(ImageAsset, job.target_id)
    if image is None or image.file_path is None:
        return
    cast = {character.id: character for character in project.cast}
    character_ids = [uuid.UUID(value) for value in job.payload.get("character_ids", [])]
    characters = [cast[character_id] for character_id in character_ids if character_id in cast]
    if not characters:
        return
    scene_image = await read_image(storage, image.file_path)
    await session.commit()

    detected = await text_provider.detect_character_regions(
        scene=RegionScene(
            image=scene_image,
            characters=[
                CastMember(
                    name=character.name,
                    personality=character.personality,
                    visual_description=character.visual_description,
                )
                for character in characters
            ],
        )
    )
    project, scene = await get_scene(session, image.scene_id, for_update=True)
    image = await session.get(ImageAsset, job.target_id, populate_existing=True)
    if image is None:
        return
    reason = save_found_regions(job, project, scene, image, characters, detected)
    job.result = {"is_saved": reason is None, **({"reason": reason} if reason else {})}


def save_found_regions(
    job: Job,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    characters: Sequence[Character],
    detected: DetectedRegions,
) -> str | None:
    """Store found boxes on the image version (`detected`) unless its regions changed
    since `job` was queued (`payload.previous`: an edit is never overwritten) or the
    scene's lip-sync clip is generating; returns why they were not saved (None: saved). A
    change of the current image's regions sends a lip-sync clip made from other boxes
    back to draft. The caller holds the scene's project lock."""
    regions: list[dict[str, Any]] = [
        {
            "character_id": str(character.id),
            "box": list(box) if (box := detected.box_of(character.name)) is not None else None,
            "source": "detected",
        }
        for character in characters
    ]
    with log_context(project_id=str(project.id), scene_id=str(scene.id)):
        if image.character_regions != job.payload.get("previous"):
            logger.info("Regions of image %s changed meanwhile; detection not saved", image.id)
            return "regions_changed"
        clip = scene.current_clip
        if image.is_current and clip is not None and clip.status is ContentStatus.generating:
            logger.info("Lip-sync clip of scene %s is generating; detection not saved", scene.id)
            return "clip_generating"
        image.character_regions = regions
        if image.is_current:
            apply_regions_change(project, scene, speaker_tracks(scene))
    return None


# --- Editing regions ---------------------------------------------------------------------------


def _checked_box(raw: Sequence[int] | None) -> list[int] | None:
    if raw is None:
        return None
    if len(raw) != 4 or any(not 0 <= value <= REGION_SCALE for value in raw):
        raise InvalidInputError(f"A box is [ymin, xmin, ymax, xmax], each 0 to {REGION_SCALE}.")
    ymin, xmin, ymax, xmax = raw
    if ymax <= ymin or xmax <= xmin:
        raise InvalidInputError("A box needs ymin < ymax and xmin < xmax.")
    return [int(value) for value in raw]


async def update_regions(
    session: AsyncSession,
    scene_id: uuid.UUID,
    edits: Sequence[tuple[uuid.UUID, Sequence[int] | None]],
) -> tuple[Project, Scene, list[Invalidation]]:
    """The user's boxes for characters shown in the scene (null: not visible) on its
    current image; commits. Changed boxes become `edited`; characters not sent keep theirs.
    422 for a character not shown or a bad box; 409 for a narration scene, without a
    finished image, while a detection of it runs, while its lip-sync clip or the render is
    generating, and for a completed episode."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    check_scenes_can_change(project)
    image = _detectable_image(project, scene)
    check_driven_clip_not_generating(scene)
    if await active_detection(session, image) is not None:
        raise InvalidTransitionError(
            "The characters of this image are being found; wait until it finishes.",
            details={"scene_id": str(scene.id), "reason": "already_detecting"},
        )
    shown = [str(character_id) for character_id in scene.character_ids]
    current = {str(entry["character_id"]): entry for entry in image.character_regions or []}
    changed = dict(current)
    for character_id, raw_box in edits:
        key = str(character_id)
        if key not in shown:
            raise InvalidInputError(
                "Every character must be shown in the scene.", {"character_id": key}
            )
        box = _checked_box(raw_box)
        before = current.get(key)
        if before is not None and before.get("box") == box:
            continue
        source: RegionSource = "edited"
        changed[key] = {"character_id": key, "box": box, "source": source}
    regions = [changed[key] for key in shown if key in changed]
    if regions == (image.character_regions or []):
        return project, scene, []
    image.character_regions = regions
    invalidations = apply_regions_change(project, scene, speaker_tracks(scene))
    await session.commit()
    return project, scene, invalidations
