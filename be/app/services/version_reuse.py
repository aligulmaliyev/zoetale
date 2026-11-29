"""M36: "Use this version again" for a current version that went back to draft.

A `draft` current version with a file returns to review (`draft -> pending_approval`, the
restore transition) only when what it would be made from now is what it was made from;
otherwise 409 `inputs_changed` names the inputs that changed (`details.changed`). No new
generation is started, so nothing is paid.

What is compared:
- image: the style, the image prompt, and the rest of the queued prompt (characters, looks,
  subjects, setting); the design views sent equal what the scene would send now; scene 1's
  and the previous scene's images, a location, or another scene's image an edit started
  from (M36 item 27) are still what they were. An edit is checked through the version it
  edited. An uploaded image has no inputs.
- end frame: drawn from the scene's current approved image with the current end state.
- clip: made from the current approved image with the current motion prompt and end frame,
  covering the current speech; a lip-sync clip from the current speech and boxes.
- speech: the text, voice, style, and respelled text (M36 pronunciations) of its job.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ImageKind, JobType
from app.db.models.asset import AudioAsset, ImageAsset, LineAudioAsset, VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import InputsChangedError, InvalidTransitionError
from app.services.animation_service import ClipContext, clip_covers_audio, scene_audio_ms
from app.services.character_regions import speaker_tracks
from app.services.end_frame_service import end_frame_prompt
from app.services.project_loading import get_line, get_scene
from app.services.state_machine import (
    END_FRAME,
    Asset,
    Invalidation,
    check_scenes_can_change,
    clip_speaker_regions,
    is_audio_driven,
    is_driven_by_current_speech,
    set_restored_asset_status,
)
from app.services.storyboard_service import (
    BACKGROUND_CROWD_LINE,
    KIT_TEXT_RULE,
    NO_OTHERS_LINE,
    ONLY_LISTED_CHARACTERS_LINE,
    RECURRING_SUBJECT_LINE,
    UPLOADED_IMAGE_SNAPSHOT,
    reference_views_for,
    scene_image_prompt,
    scene_subjects,
)
from app.services.voiceover_service import speech_inputs, voice_for

# How many edits deep an edited image's source is followed.
_MAX_EDIT_DEPTH = 10


def _entries(asset: ImageAsset | VideoClipAsset, kind: str) -> list[str]:
    return [str(item["id"]) for item in asset.reference_snapshot if item.get("type") == kind]


def _is_current_approved_image(scene: Scene, image_id: str) -> bool:
    image = scene.current_image
    return (
        image is not None and str(image.id) == image_id and image.status is ContentStatus.approved
    )


async def _image_changes(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    max_references: int,
    depth: int = 0,
) -> list[str]:
    snapshot = image.prompt_snapshot or ""
    if snapshot == UPLOADED_IMAGE_SNAPSHOT:
        return []
    changed: list[str]
    if image.kind is ImageKind.end_frame:
        changed = []
        if not any(_is_current_approved_image(scene, item) for item in _entries(image, "image")):
            changed.append("scene_image")
        if snapshot != end_frame_prompt(project, scene, allow_kit_text=KIT_TEXT_RULE in snapshot):
            changed.append("end_state")
        return changed
    scenes = {str(item.id): item for item in project.scenes}
    changed = []
    for source_id in _entries(image, "image"):
        source = await session.get(ImageAsset, uuid.UUID(source_id))
        if source is None or source.file_path is None:
            changed.append("reference_image")
        elif source.scene_id == scene.id:
            # An edit of this scene's own version: it is as current as the version it edited.
            if depth >= _MAX_EDIT_DEPTH:
                changed.append("reference_image")
            else:
                changed += await _image_changes(
                    session, project, scene, source, max_references, depth + 1
                )
        else:
            owner = next((item for item in scenes.values() if item.id == source.scene_id), None)
            if owner is None or not _is_current_approved_image(owner, source_id):
                changed.append("scene_image")
    made = await _job_payload(session, image.id, JobType.generate_image)
    if made.get("edit_of") or made.get("source_scene_id"):
        # An edit's prompt is its instruction: the scene's own prompt is not in it.
        return sorted(set(changed))
    # Release 1.9: drawn with or without a background crowd (older versions: without); the
    # rest of the prompt is compared with what the version was made with.
    had_crowd = BACKGROUND_CROWD_LINE in snapshot
    if had_crowd != scene.has_background_crowd:
        changed.append("background_crowd")
    # Kit text applies to later images only: compared with what the version was made with.
    settings_prompt = scene_image_prompt(
        project,
        scene,
        max_references,
        has_background_crowd=had_crowd,
        allow_kit_text=KIT_TEXT_RULE in snapshot,
    )
    # Made before M36 / M37 added these lines: they are not inputs the user changed.
    for line in (ONLY_LISTED_CHARACTERS_LINE, NO_OTHERS_LINE):
        if line not in snapshot:
            settings_prompt = settings_prompt.replace(f"\n\n{line}", "")
    # Made before release 1.9 dropped the recurring subjects' names from the prompt.
    made_prompt = snapshot
    for name, _ in scene_subjects(project, scene):
        made_prompt = made_prompt.replace(
            f"{RECURRING_SUBJECT_LINE} {name.strip()}: ", f"{RECURRING_SUBJECT_LINE} "
        )
    if scene.image_prompt.strip() not in snapshot:
        changed.append("image_prompt")
    elif not made_prompt.startswith(settings_prompt):
        changed.append("characters")
    sent_views = set(_entries(image, "character_design"))
    by_id = {character.id: character for character in project.scene_cast}
    views_now: set[str] = set()
    for selected in reference_views_for(project, scene, max_references=max_references):
        view = by_id[selected.character_id].current_design(selected.view)
        if view is not None and view.file_path is not None:
            views_now.add(str(view.id))
    if sent_views != views_now:
        changed.append("characters")
    for previous_id in _entries(image, "previous_scene"):
        previous = next(
            (item for item in project.scenes if item.position == scene.position - 1), None
        )
        if previous is None or not _is_current_approved_image(previous, previous_id):
            changed.append("scene_image")
    for location_id in _entries(image, "location"):
        if str(scene.location_id) != location_id:
            changed.append("reference_image")
    return sorted(set(changed))


def _clip_changes(
    project: Project, scene: Scene, clip: VideoClipAsset, context: ClipContext
) -> list[str]:
    changed: list[str] = []
    image = scene.current_image
    if (
        image is None
        or image.status is not ContentStatus.approved
        or str(image.id) not in (_entries(clip, "scene_image"))
    ):
        changed.append("scene_image")
    if scene.motion_prompt.strip() and scene.motion_prompt.strip() not in (
        clip.prompt_snapshot or ""
    ):
        changed.append("motion_prompt")
    end_frames = _entries(clip, END_FRAME)
    end_frame = scene.current_end_frame
    if end_frames and (
        end_frame is None
        or str(end_frame.id) != end_frames[0]
        or end_frame.status is not ContentStatus.approved
    ):
        changed.append("end_frame")
    if is_audio_driven(clip):
        if not is_driven_by_current_speech(project, scene, clip):
            changed.append("speech")
        made_with = clip_speaker_regions(clip)
        if made_with is not None and made_with != speaker_tracks(scene):
            changed.append("regions")
    else:
        audio_ms = scene_audio_ms(project, scene, context.gaps)
        if audio_ms is not None and not clip_covers_audio(clip, audio_ms, context):
            changed.append("duration")
    return changed


async def _job_payload(
    session: AsyncSession, asset_id: uuid.UUID, job_type: JobType
) -> dict[str, Any]:
    payload = await session.scalar(
        select(Job.payload)
        .where(Job.target_id == asset_id, Job.job_type == job_type)
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    return dict(payload or {})


def _speech_changes(
    made: dict[str, Any], now: dict[str, str], text_now: str, text: str
) -> list[str]:
    changed: list[str] = []
    if text != text_now:
        changed.append("text")
    # Speech made before M36 recorded no voice: it cannot be shown to be the same.
    if made.get("voice") != now["voice"]:
        changed.append("voice")
    if (made.get("style") or "") != (now["style"] or ""):
        changed.append("style")
    if made.get("spoken", text) != now["spoken"] and "text" not in changed:
        changed.append("pronunciation")
    return changed


def _reuse(
    project: Project, asset: Asset | None, changed: list[str], what: str
) -> list[Invalidation]:
    check_scenes_can_change(project)
    if asset is None or asset.status is not ContentStatus.draft or asset.file_path is None:
        raise InvalidTransitionError(
            f"Only a finished {what} that went back to draft can be used again.",
            details={"asset_id": str(asset.id) if asset is not None else None},
        )
    if changed:
        raise InputsChangedError(
            f"This {what} was made from inputs that changed since: {', '.join(changed)}. "
            "Make a new one instead.",
            details={"asset_id": str(asset.id), "changed": changed},
        )
    return set_restored_asset_status(project, asset)


async def reuse_image(
    session: AsyncSession,
    scene_id: uuid.UUID,
    *,
    kind: ImageKind,
    max_character_references: int,
) -> list[Invalidation]:
    """The scene's current image (or end frame) back to review; commits."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    image = scene.current_end_frame if kind is ImageKind.end_frame else scene.current_image
    changed = (
        await _image_changes(session, project, scene, image, max_character_references)
        if image is not None
        else []
    )
    what = "end frame" if kind is ImageKind.end_frame else "image"
    invalidations = _reuse(project, image, changed, what)
    await session.commit()
    return invalidations


async def reuse_clip(
    session: AsyncSession, scene_id: uuid.UUID, context: ClipContext
) -> list[Invalidation]:
    """The scene's current clip back to review; commits."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    clip = scene.current_clip
    changed = _clip_changes(project, scene, clip, context) if clip is not None else []
    invalidations = _reuse(project, clip, changed, "clip")
    await session.commit()
    return invalidations


async def reuse_scene_audio(session: AsyncSession, scene_id: uuid.UUID) -> list[Invalidation]:
    """A narration scene's current audio back to review; commits."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    audio: AudioAsset | None = scene.current_audio
    changed: list[str] = []
    if audio is not None:
        made = await _job_payload(session, audio.id, JobType.generate_audio)
        text = audio.prompt_snapshot or ""
        changed = _speech_changes(
            made, speech_inputs(project, scene.narration), scene.narration, text
        )
    invalidations = _reuse(project, audio, changed, "audio")
    await session.commit()
    return invalidations


async def reuse_line_audio(session: AsyncSession, line_id: uuid.UUID) -> list[Invalidation]:
    """A line's current audio back to review; commits."""
    project, _, line = await get_line(session, line_id, for_update=True)
    audio: LineAudioAsset | None = line.current_audio
    changed: list[str] = []
    if audio is not None:
        voice, style = voice_for(project, line)
        made = await _job_payload(session, audio.id, JobType.generate_line_audio)
        if "voice" not in made:
            # Line audio recorded its voice and style on the version itself.
            made = {**made, "voice": audio.voice_snapshot, "style": audio.style_snapshot or ""}
        changed = _speech_changes(
            made,
            speech_inputs(project, line.text, voice=voice, style=style or ""),
            line.text,
            audio.prompt_snapshot or "",
        )
    invalidations = _reuse(project, audio, changed, "line audio")
    await session.commit()
    return invalidations
