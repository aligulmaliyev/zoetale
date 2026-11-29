import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status

from app.api.deps import (
    ClipContextDep,
    EstimatorDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    TtsProvidersDep,
)
from app.db.enums import ImageKind
from app.legal.terms import require_likeness_consent
from app.schemas.asset import AudioAssetList, AudioAssetRead, ImageAssetList, ImageAssetRead
from app.schemas.job import JobRead
from app.schemas.regenerate import SpeechRegenerate, reason_of
from app.schemas.scene import (
    CharacterRegionsUpdate,
    DialogueLineRead,
    ImageRegenerate,
    InvalidationRead,
    LineChangeRead,
    LineCreate,
    SceneChangeRead,
    SceneRead,
    SceneRewrite,
    SceneSplit,
    SceneSplitRead,
    SceneUpdate,
)
from app.services import (
    character_regions,
    line_service,
    scene_rewrite_service,
    scene_service,
    storyboard_service,
    version_reuse,
    voiceover_service,
)
from app.services.project_loading import get_project, get_scene

router = APIRouter(prefix="/scenes", tags=["scenes"])


async def _scene_read(session: SessionDep, scene_id: uuid.UUID) -> SceneRead:
    """Reload after a change so the response shows every server-side effect."""
    _, scene = await get_scene(session, scene_id)
    return SceneRead.from_model(scene)


@router.patch("/{scene_id}")
async def update_scene(
    scene_id: uuid.UUID, body: SceneUpdate, session: SessionDep, estimator: EstimatorDep
) -> SceneChangeRead:
    """Edit narration / image_prompt / position / character_ids (episode) / motion_prompt /
    ambient_mode (an explicit null follows the project's default) / has_background_crowd.

    `invalidations` lists what became stale (script back to review, image or audio back to
    draft, render back to draft, project stage moved back) and why.
    """
    _, _, invalidations = await scene_service.update_scene(
        session,
        scene_id,
        narration=body.narration,
        image_prompt=body.image_prompt,
        position=body.position,
        character_ids=body.character_ids,
        motion_prompt=body.motion_prompt,
        is_ambient_mode_set="ambient_mode" in body.model_fields_set,
        ambient_mode=body.ambient_mode,
        is_location_set="location_id" in body.model_fields_set,
        location_id=body.location_id,
        clip_source=body.clip_source,
        subject_ids=body.subject_ids,
        end_frame=body.end_frame,
        end_state=body.end_state,
        has_background_crowd=body.has_background_crowd,
        estimator=estimator,
    )
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.delete("/{scene_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scene(scene_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    await scene_service.delete_scene(session, scene_id, storage=storage)


@router.post("/{scene_id}/rewrite", status_code=status.HTTP_202_ACCEPTED)
async def rewrite_scene(
    scene_id: uuid.UUID, body: SceneRewrite, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """Queue a rewrite suggestion of the scene's script (`scene_rewrite` on the finished
    job); nothing changes until it is applied with the usual edits."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await scene_rewrite_service.queue_scene_rewrite(
        session, project, scene, instruction=body.instruction, estimator=estimator
    )
    return JobRead.model_validate(job)


@router.post("/{scene_id}/split")
async def split_scene(
    scene_id: uuid.UUID, body: SceneSplit, session: SessionDep, storage: StorageDep
) -> SceneSplitRead:
    """Split the scene in two at `at`; the second part becomes a new scene after it."""
    _, _, new_scene, invalidations = await scene_service.split_scene(
        session, scene_id, at=body.at, storage=storage
    )
    return SceneSplitRead(
        scene=await _scene_read(session, scene_id),
        new_scene=await _scene_read(session, new_scene.id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/merge-next")
async def merge_next_scene(
    scene_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> SceneChangeRead:
    """Join the next scene into this one and delete it with its media (409 for the last)."""
    _, _, invalidations = await scene_service.merge_next_scene(session, scene_id, storage=storage)
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/script/approve")
async def approve_script(scene_id: uuid.UUID, session: SessionDep) -> SceneRead:
    await scene_service.approve_script(session, scene_id)
    return await _scene_read(session, scene_id)


@router.post("/{scene_id}/image/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_image(
    scene_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    body: ImageRegenerate | None = None,
) -> JobRead:
    """A new image version; with an `instruction`, an edit of the current image."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await storyboard_service.queue_image_regeneration(
        session,
        project,
        scene,
        max_character_references=settings.image_max_character_references,
        estimator=estimator,
        instruction=body.instruction.strip() if body and body.instruction else None,
        reason=reason_of(body.reason if body else None),
        source_scene_id=body.source_scene_id if body else None,
    )
    return JobRead.model_validate(job)


@router.post("/{scene_id}/image/upload")
async def upload_image(
    scene_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="PNG, JPEG, or WEBP; at most 10 MB.")],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    likeness_consent: Annotated[bool, Form()] = False,
) -> SceneRead:
    """Use your own image for the scene: a new image version waiting for review (no paid
    generation). M52: `likeness_consent` must be true (the image may show a person, and its
    clip can move their lips): 422 otherwise, nothing stored. 422 for another file type,
    413 when too large."""
    consent_at = require_likeness_consent(likeness_consent)
    data = await file.read(settings.style_image_max_bytes + 1)
    project, scene = await get_scene(session, scene_id, for_update=True)
    await storyboard_service.upload_scene_image(
        session,
        project,
        scene,
        data=data,
        storage=storage,
        max_bytes=settings.style_image_max_bytes,
        likeness_consent_at=consent_at,
    )
    return await _scene_read(session, scene_id)


@router.post("/{scene_id}/image/approve")
async def approve_image(
    scene_id: uuid.UUID,
    session: SessionDep,
    estimator: EstimatorDep,
    clip_context: ClipContextDep,
) -> SceneRead:
    """Approve the current image. M26: a lip-sync scene with several characters gets its
    character regions detected (a small paid text call; skipped without a key or budget).
    M36: a scene now ready gets its clip when the project starts clips early."""
    await storyboard_service.approve_scene_image(
        session, scene_id, estimator=estimator, clip_context=clip_context
    )
    return await _scene_read(session, scene_id)


@router.patch("/{scene_id}/image/regions")
async def update_image_regions(
    scene_id: uuid.UUID, body: CharacterRegionsUpdate, session: SessionDep
) -> SceneChangeRead:
    """M26: correct where characters are on the current image (`box` [ymin, xmin, ymax,
    xmax] 0-1000, null: not visible); the boxes become `edited`. A lip-sync clip made with
    other boxes goes to draft (`regions_changed`). 422 for a character not shown or a bad
    box; 409 while a detection or the scene's lip-sync clip is running."""
    _, _, invalidations = await character_regions.update_regions(
        session, scene_id, [(region.character_id, region.box) for region in body.regions]
    )
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/image/regions/detect", status_code=status.HTTP_202_ACCEPTED)
async def detect_image_regions(
    scene_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """M26: find the shown characters on the current image again (a small paid text
    call, budgeted). 409 while one runs, while the scene's lip-sync clip generates, for a
    narration scene, or without characters or a finished image."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await character_regions.queue_detection(session, project, scene, estimator)
    return JobRead.model_validate(job)


@router.get("/{scene_id}/images")
async def list_images(scene_id: uuid.UUID, session: SessionDep) -> ImageAssetList:
    """Every image version of the scene, newest first. Project responses carry only the current."""
    images = await storyboard_service.list_scene_images(session, scene_id)
    return ImageAssetList(images=[ImageAssetRead.from_model(image) for image in images])


@router.post("/{scene_id}/images/{asset_id}/restore")
async def restore_image(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep
) -> SceneChangeRead:
    """Make an older, finished image version current again; it goes back to review.

    `invalidations` lists what became stale (the previous image, the render, the stage).
    """
    invalidations = await storyboard_service.restore_scene_image(session, scene_id, asset_id)
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/audio/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_audio(
    scene_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
    body: SpeechRegenerate | None = None,
) -> JobRead:
    project, scene = await get_scene(session, scene_id, for_update=True)
    job = await voiceover_service.queue_audio_regeneration(
        session,
        project,
        scene,
        tts_providers=tts_providers,
        estimator=estimator,
        reason=reason_of(body.reason if body else None),
    )
    return JobRead.model_validate(job)


@router.post("/{scene_id}/audio/approve")
async def approve_audio(
    scene_id: uuid.UUID, session: SessionDep, clip_context: ClipContextDep
) -> SceneRead:
    """Approve the scene's audio; a clip its new length no longer fits goes back to draft."""
    await voiceover_service.approve_scene_audio(session, scene_id, clip_context=clip_context)
    return await _scene_read(session, scene_id)


@router.post("/{scene_id}/lines", status_code=status.HTTP_201_CREATED)
async def add_line(scene_id: uuid.UUID, body: LineCreate, session: SessionDep) -> LineChangeRead:
    """Episodes only. The scene script goes back to review; `invalidations` says what else."""
    project, _, line, invalidations = await line_service.add_line(
        session,
        scene_id,
        character_id=body.character_id,
        text=body.text,
        style=body.style,
        position=body.position,
        audio_tags=body.audio_tags,
    )
    await get_project(session, project.id)
    return LineChangeRead(
        line=DialogueLineRead.from_model(line),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/lines/audio/approve")
async def approve_lines_audio(
    scene_id: uuid.UUID, session: SessionDep, clip_context: ClipContextDep
) -> SceneRead:
    """Approve every line audio of the scene that waits for review (409 if none)."""
    await voiceover_service.approve_scene_lines(session, scene_id, clip_context=clip_context)
    return await _scene_read(session, scene_id)


@router.get("/{scene_id}/audio")
async def list_audio(scene_id: uuid.UUID, session: SessionDep) -> AudioAssetList:
    """M36: every audio version of a narration scene, newest first."""
    audio = await voiceover_service.list_scene_audio(session, scene_id)
    return AudioAssetList(audio=[AudioAssetRead.from_model(item) for item in audio])


@router.post("/{scene_id}/audio/{asset_id}/restore")
async def restore_audio(
    scene_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep
) -> SceneChangeRead:
    """M36: make an older, finished audio version current again; it goes back to review
    ("Use this version again"). 409 for an episode scene (its lines have versions)."""
    invalidations = await voiceover_service.restore_scene_audio(session, scene_id, asset_id)
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


# --- M36: "Use this version again" ---------------------------------------------------------


@router.post("/{scene_id}/image/reuse")
async def reuse_image(
    scene_id: uuid.UUID, session: SessionDep, settings: SettingsDep
) -> SceneChangeRead:
    """The scene's current image, back in draft, goes back to review without a new
    generation; 409 `inputs_changed` (`details.changed`) when what it was made from changed."""
    invalidations = await version_reuse.reuse_image(
        session,
        scene_id,
        kind=ImageKind.scene,
        max_character_references=settings.image_max_character_references,
    )
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/end-frame/reuse")
async def reuse_end_frame(
    scene_id: uuid.UUID, session: SessionDep, settings: SettingsDep
) -> SceneChangeRead:
    """The scene's current end frame back to review (as the image reuse)."""
    invalidations = await version_reuse.reuse_image(
        session,
        scene_id,
        kind=ImageKind.end_frame,
        max_character_references=settings.image_max_character_references,
    )
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/clip/reuse")
async def reuse_clip(
    scene_id: uuid.UUID, session: SessionDep, clip_context: ClipContextDep
) -> SceneChangeRead:
    """The scene's current clip back to review (as the image reuse)."""
    invalidations = await version_reuse.reuse_clip(session, scene_id, clip_context)
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{scene_id}/audio/reuse")
async def reuse_audio(scene_id: uuid.UUID, session: SessionDep) -> SceneChangeRead:
    """A narration scene's current audio back to review (as the image reuse)."""
    invalidations = await version_reuse.reuse_scene_audio(session, scene_id)
    return SceneChangeRead(
        scene=await _scene_read(session, scene_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )
