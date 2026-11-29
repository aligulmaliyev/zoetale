"""M33 Q6: the end frame an AI clip ends on (`plans/milestones/M33/M33-decisions.md` 16).

A scene with `end_frame = on` gets an end-frame image: an edit of its approved image showing
the scene's `end_state` (one English sentence, written with the motion prompt and editable).
It is an image version of the scene (`image_assets.kind = end_frame`), made by the usual
`generate_image` job as an edit (reserved like any image, checked like any image), and
approved on the clip card. The Wan job sends it as the last frame of the clip's last
segment. A new end frame sends a clip made with the old one to draft; the scene image
leaving `approved` sends the end frame to draft (`state_machine`).
"""

import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ImageKind, JobType, ProjectStage
from app.db.models.asset import ImageAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import InvalidTransitionError, NotFoundError
from app.services.asset_versions import start_new_version
from app.services.job_service import create_job
from app.services.project_loading import get_scene
from app.services.project_settings import effective_settings
from app.services.spending import CostEstimator, reserve, scene_image_estimate
from app.services.state_machine import (
    check_clip_not_generating,
    check_scenes_can_change,
    check_stage_reached,
    set_asset_status,
    uses_end_frame,
)
from app.services.storyboard_service import build_edit_prompt


def end_frame_instruction(end_state: str) -> str:
    """The edit that turns the scene's image into the shot's last frame."""
    return (
        f"Show the last moment of this shot: {end_state.strip()} Keep the same characters, "
        "objects, place, light, framing, and style; change only the poses, positions, and "
        "expressions this describes"
    )


def end_frame_prompt(project: Project, scene: Scene, *, allow_kit_text: bool | None = None) -> str:
    """`allow_kit_text` overrides the project's own (version reuse)."""
    return build_edit_prompt(
        instruction=end_frame_instruction(scene.end_state),
        aspect_ratio=effective_settings(project).aspect_ratio,
        allow_kit_text=project.allow_kit_text if allow_kit_text is None else allow_kit_text,
    )


def end_frame_cost(project: Project, scene: Scene, estimator: CostEstimator) -> Decimal:
    """What one end frame of the scene costs (an image edit)."""
    return scene_image_estimate(
        estimator,
        prompt_chars=len(end_frame_prompt(project, scene)),
        is_episode=project.is_cartoon,
    )


def _check_can_make(project: Project, scene: Scene) -> ImageAsset:
    """The approved image the end frame is drawn from; 409 unless one can be made."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    if not uses_end_frame(scene):
        raise InvalidTransitionError(
            "Switch the scene's end frame on first.",
            details={"scene_id": str(scene.id), "reason": "end_frame_off"},
        )
    image = scene.current_image
    if image is None or image.status is not ContentStatus.approved or image.file_path is None:
        raise InvalidTransitionError(
            "Approve the scene's image before making its end frame.",
            details={"scene_id": str(scene.id), "reason": "image_not_approved"},
        )
    if not scene.end_state.strip():
        raise InvalidTransitionError(
            "Write the scene's end state first (or rewrite its motion prompt).",
            details={"scene_id": str(scene.id), "reason": "end_state_missing"},
        )
    # A new end frame sends a clip made with the current one to draft.
    check_clip_not_generating(scene)
    return image


async def queue_end_frame(
    session: AsyncSession, scene_id: uuid.UUID, *, estimator: CostEstimator
) -> Job:
    """A new end-frame version (`generating`) and its image job, reserved; commits. The
    previous end frame is kept and invalidated like any regenerated image."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    image = _check_can_make(project, scene)
    asset = await start_new_version(
        session,
        project,
        scene,
        ImageAsset(
            kind=ImageKind.end_frame,
            prompt_snapshot=end_frame_prompt(project, scene),
            reference_snapshot=[],
        ),
    )
    job = create_job(
        session,
        project,
        JobType.generate_image,
        target_id=asset.id,
        payload={
            "scene_id": str(scene.id),
            "version": asset.version,
            "edit_of": str(image.id),
            "end_frame": True,
        },
    )
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


async def approve_end_frame(session: AsyncSession, scene_id: uuid.UUID) -> tuple[Project, Scene]:
    """Approve the scene's current end frame; commits."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    end_frame = scene.current_end_frame
    if end_frame is None:
        raise NotFoundError("The scene has no end frame.", {"scene_id": str(scene.id)})
    set_asset_status(project, end_frame, ContentStatus.approved)
    await session.commit()
    return project, scene
