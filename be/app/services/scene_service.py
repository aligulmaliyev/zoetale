"""Scene changes made by the user: add, edit, reorder, delete, approve scripts.

Each function locks the project, validates through the state machine, and commits.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import AmbientMode, ClipSource, ContentStatus, EndFrameMode, FeatureKey
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.errors import InvalidInputError, InvalidTransitionError
from app.providers.base import MAX_CAST_PER_EPISODE, MAX_LINES_PER_SCENE, MAX_NARRATION_CAST
from app.services.ambience_service import set_scene_ambient_mode
from app.services.animation_service import check_lip_sync_possible
from app.services.character_regions import queue_detection_if_needed
from app.services.generation_access import check_can_use_platform_engines, check_feature
from app.services.project_loading import get_project, get_scene
from app.services.recurring_subjects import set_scene_subjects
from app.services.script_service import (
    MAX_SCENES_PER_PROJECT,
    approve_all_scripts,
    approve_scene_script,
    check_no_script_job,
)
from app.services.spending import FREE, CostEstimator
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    apply_end_frame_switch,
    apply_lines_changed,
    apply_motion_prompt_edit,
    apply_scene_edit,
    apply_scene_images_change,
    apply_scenes_changed,
    check_scenes_can_change,
)
from app.storage.local import LocalStorage, line_dir_path, scene_dir_paths


def _check_position(position: int, scene_count: int) -> None:
    if not 0 <= position < scene_count:
        raise InvalidInputError(
            f"Position must be between 0 and {scene_count - 1}.",
            {"position": position, "scene_count": scene_count},
        )


def _renumber(project: Project) -> None:
    for position, scene in enumerate(project.scenes):
        scene.position = position


def _check_narration_for_format(project: Project, narration: str | None, *, is_new: bool) -> None:
    """Narration scenes need narration text (to create); episode scenes have lines instead."""
    if project.is_cartoon and narration is not None:
        raise InvalidInputError(
            "Episode scenes have dialogue lines instead of narration.",
            {"project_id": str(project.id)},
        )
    if not project.is_cartoon and is_new and narration is None:
        raise InvalidInputError("A scene needs narration.", {"project_id": str(project.id)})


def _check_character_ids(project: Project, character_ids: list[uuid.UUID]) -> None:
    """422 unless every id is a member of the project's cast (an episode's, or M34 a
    narration project's library characters), each at most once."""
    known = {character.id for character in project.scene_cast}
    unknown = [str(character_id) for character_id in character_ids if character_id not in known]
    if unknown:
        raise InvalidInputError(
            "Some characters are not in the project's cast.", {"character_ids": unknown}
        )
    if len(set(character_ids)) != len(character_ids):
        raise InvalidInputError("Each character can appear once per scene.", {})
    limit = MAX_CAST_PER_EPISODE if project.is_cartoon else MAX_NARRATION_CAST
    if len(character_ids) > limit:
        raise InvalidInputError(f"A scene shows at most {limit} characters.", {})


def _check_location(project: Project, location_id: uuid.UUID | None) -> None:
    """422 unless the scene is an episode scene and the location belongs to its series."""
    if not project.is_cartoon or project.series is None:
        raise InvalidInputError(
            "Only episode scenes are set in a series location.", {"project_id": str(project.id)}
        )
    if location_id is not None and location_id not in {
        location.id for location in project.series.locations
    }:
        raise InvalidInputError(
            "The location does not belong to this series.", {"location_id": str(location_id)}
        )


def _set_character_links(scene: Scene, character_ids: list[uuid.UUID]) -> None:
    """Replace the scene's characters, keeping existing links (and their ids) where possible."""
    existing = {link.character_id: link for link in scene.character_links}
    links = []
    for position, character_id in enumerate(character_ids):
        link = existing.get(character_id) or SceneCharacter(character_id=character_id)
        link.position = position
        links.append(link)
    scene.character_links = links


async def add_scene(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    narration: str | None,
    image_prompt: str,
    position: int | None,
    character_ids: list[uuid.UUID] | None = None,
) -> tuple[Project, Scene, list[Invalidation]]:
    """Insert a `pending_approval` scene at `position` (default: last).

    Narration scenes need `narration`; episode scenes take none (their lines are added
    afterwards) and may name the characters in the image.
    """
    project = await get_project(session, project_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    _check_narration_for_format(project, narration, is_new=True)
    if character_ids:
        _check_character_ids(project, character_ids)
    if len(project.scenes) >= MAX_SCENES_PER_PROJECT:
        raise InvalidTransitionError(
            f"A project has at most {MAX_SCENES_PER_PROJECT} scenes.",
            {"project_id": str(project.id)},
        )
    if position is None:
        position = len(project.scenes)
    _check_position(position, len(project.scenes) + 1)

    scene = Scene(
        position=position,
        narration=narration or "",
        image_prompt=image_prompt,
        image_assets=[],
        audio_assets=[],
        clip_assets=[],
        current_image=None,
        current_audio=None,
        current_clip=None,
        current_end_frame=None,
        lines=[],
        character_links=[],
    )
    if character_ids:
        _set_character_links(scene, character_ids)
    project.scenes.insert(position, scene)
    _renumber(project)
    await session.flush()
    invalidations = apply_scenes_changed(project)
    await session.commit()
    return project, scene, invalidations


async def update_scene(
    session: AsyncSession,
    scene_id: uuid.UUID,
    *,
    narration: str | None,
    image_prompt: str | None,
    position: int | None,
    character_ids: list[uuid.UUID] | None = None,
    motion_prompt: str | None = None,
    is_ambient_mode_set: bool = False,
    ambient_mode: AmbientMode | None = None,
    is_location_set: bool = False,
    location_id: uuid.UUID | None = None,
    clip_source: ClipSource | None = None,
    subject_ids: list[uuid.UUID] | None = None,
    end_frame: EndFrameMode | None = None,
    end_state: str | None = None,
    has_background_crowd: bool | None = None,
    estimator: CostEstimator = FREE,
) -> tuple[Project, Scene, list[Invalidation]]:
    """Edit narration / image_prompt / characters (episode) / motion prompt / ambient mode
    and/or move the scene; returns what became stale. A new motion prompt makes only the
    clip draft; a new ambient mode (`is_ambient_mode_set`; None: follow the default) only
    the render. M33 Q6: switching `end_frame` makes an AI clip draft; a new `end_state`
    applies to the next end frame. Release 1.9: switching `has_background_crowd` sends the
    image to draft."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    await check_no_script_job(session, project)
    _check_narration_for_format(project, narration, is_new=False)
    if character_ids is not None:
        _check_character_ids(project, character_ids)
    is_narration_changed = narration is not None and narration != scene.narration
    is_image_prompt_changed = image_prompt is not None and image_prompt != scene.image_prompt
    is_characters_changed = character_ids is not None and character_ids != scene.character_ids
    is_location_changed = is_location_set and location_id != scene.location_id
    if is_location_changed:
        _check_location(project, location_id)
    new_position = position if position is not None and position != scene.position else None
    if new_position is not None:
        _check_position(new_position, len(project.scenes))
        check_scenes_can_change(project)

    invalidations = apply_scene_edit(
        project,
        scene,
        is_narration_changed=is_narration_changed,
        # The setting, like the image prompt, is a storyboard input: only the image goes
        # back to draft.
        is_image_prompt_changed=is_image_prompt_changed or is_location_changed,
        is_characters_changed=is_characters_changed,
    )
    if is_location_changed:
        scene.location_id = location_id
    if character_ids is not None and is_characters_changed:
        _set_character_links(scene, character_ids)
    if narration is not None and is_narration_changed:
        scene.narration = narration
    if image_prompt is not None and is_image_prompt_changed:
        scene.image_prompt = image_prompt
    if subject_ids is not None:
        # M33: the recurring subjects its image shows (narration only).
        invalidations += set_scene_subjects(project, scene, subject_ids)
    if has_background_crowd is not None and has_background_crowd != scene.has_background_crowd:
        invalidations += apply_scene_images_change(
            project, [scene], InvalidationReason.background_crowd_changed
        )
        scene.has_background_crowd = has_background_crowd
    if motion_prompt is not None and motion_prompt.strip() != scene.motion_prompt:
        invalidations += apply_motion_prompt_edit(project, scene)
        scene.motion_prompt = motion_prompt.strip()
    if is_ambient_mode_set:
        invalidations += set_scene_ambient_mode(project, scene, ambient_mode)
    if end_frame is not None and end_frame is not scene.end_frame:
        invalidations += apply_end_frame_switch(project, scene)
        scene.end_frame = end_frame
    if end_state is not None:
        scene.end_state = end_state.strip()
    if clip_source is not None and clip_source is not scene.clip_source:
        # How the next clip is made; the current clip stays as it is.
        check_scenes_can_change(project)
        if clip_source is ClipSource.lip_sync:
            # M25: a platform engine (allowed roles only); M26: the regions come after.
            check_can_use_platform_engines()
            check_feature(FeatureKey.lip_sync)
            check_lip_sync_possible(project, scene, check_regions=False)
        scene.clip_source = clip_source
        # M26: several characters in the picture need their regions (best effort).
        await queue_detection_if_needed(session, project, scene, estimator)
    if new_position is not None:
        others = [other for other in project.scenes if other is not scene]
        others.insert(new_position, scene)
        for index, other in enumerate(others):
            other.position = index
        # Keep the in-memory order in step with positions; scene 1 is project.scenes[0].
        project.scenes.sort(key=lambda other: other.position)
        await session.flush()
        invalidations += apply_scenes_changed(project)
    await session.commit()
    return project, scene, invalidations


async def delete_scene(
    session: AsyncSession, scene_id: uuid.UUID, *, storage: LocalStorage
) -> list[Invalidation]:
    """Remove the scene, renumber the rest, and delete the scene's media folders."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    line_audio = [line.current_audio for line in scene.lines] if project.is_cartoon else []
    for asset in (
        scene.current_image,
        scene.current_end_frame,
        scene.current_audio,
        scene.current_clip,
        *line_audio,
    ):
        if asset is not None and asset.status is ContentStatus.generating:
            raise InvalidTransitionError(
                "The scene has media being generated; wait until it finishes to delete it.",
                details={"scene_id": str(scene.id), "asset_id": str(asset.id)},
            )

    project.scenes.remove(scene)
    _renumber(project)
    await session.flush()
    invalidations = apply_scenes_changed(project)
    await session.commit()
    for relative_dir in scene_dir_paths(project.id, scene_id):
        await storage.remove_dir(relative_dir)
    return invalidations


def _check_not_generating(scene: Scene, *, lines: list[DialogueLine] | None = None) -> None:
    """409 while any media of the scene (or of the given lines) is being generated."""
    line_audio = [line.current_audio for line in (scene.lines if lines is None else lines)]
    for asset in (
        scene.current_image,
        scene.current_end_frame,
        scene.current_audio,
        scene.current_clip,
        *line_audio,
    ):
        if asset is not None and asset.status is ContentStatus.generating:
            raise InvalidTransitionError(
                "The scene has media being generated; wait until it finishes.",
                details={"scene_id": str(scene.id), "asset_id": str(asset.id)},
            )


def _copy_line(line: DialogueLine, position: int) -> DialogueLine:
    """The same line in another scene: text, speaker, style, and audio tags, without audio."""
    return DialogueLine(
        position=position,
        character_id=line.character_id,
        text=line.text,
        style=line.style,
        audio_tags=list(line.audio_tags),
        audio_assets=[],
        current_audio=None,
    )


async def split_scene(
    session: AsyncSession, scene_id: uuid.UUID, *, at: int, storage: LocalStorage
) -> tuple[Project, Scene, Scene, list[Invalidation]]:
    """Split a scene in two; the second part becomes a new scene right after it.

    Narration: `at` is a character offset; the text before it stays and the rest moves (both
    parts non-empty). The new scene copies the image and motion prompts; the original keeps
    its image (its prompt is unchanged) while its shorter narration sends its script to
    review and its audio to draft. Episodes: `at` is a line index; the lines from it move to
    the new scene, which shows the same characters, as new lines without audio.
    """
    project, scene = await get_scene(session, scene_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    if len(project.scenes) >= MAX_SCENES_PER_PROJECT:
        raise InvalidTransitionError(
            f"A project has at most {MAX_SCENES_PER_PROJECT} scenes.",
            {"project_id": str(project.id)},
        )
    new_scene = Scene(
        position=scene.position + 1,
        narration="",
        image_prompt=scene.image_prompt,
        subject_ids=list(scene.subject_ids),
        motion_prompt=scene.motion_prompt,
        has_background_crowd=scene.has_background_crowd,
        image_assets=[],
        audio_assets=[],
        clip_assets=[],
        current_image=None,
        current_audio=None,
        current_clip=None,
        current_end_frame=None,
        lines=[],
        character_links=[],
    )
    # Same image prompt, same characters (M34: narration scenes show library characters).
    _set_character_links(new_scene, scene.character_ids)
    moved_line_ids: list[uuid.UUID] = []
    if project.is_cartoon:
        if not 0 < at < len(scene.lines):
            raise InvalidInputError(
                "Split an episode scene between two of its lines.",
                {"at": at, "line_count": len(scene.lines)},
            )
        moving = list(scene.lines[at:])
        _check_not_generating(scene, lines=moving)
        new_scene.lines = [_copy_line(line, position) for position, line in enumerate(moving)]
        for line in moving:
            scene.lines.remove(line)
        moved_line_ids = [line.id for line in moving]
        invalidations = apply_lines_changed(project, scene)
    else:
        before, after = scene.narration[:at].strip(), scene.narration[at:].strip()
        if not before or not after:
            raise InvalidInputError(
                "Both parts of a split scene need narration.",
                {"at": at, "narration_length": len(scene.narration)},
            )
        invalidations = apply_scene_edit(
            project, scene, is_narration_changed=True, is_image_prompt_changed=False
        )
        scene.narration = before
        new_scene.narration = after
    project.scenes.insert(scene.position + 1, new_scene)
    _renumber(project)
    await session.flush()
    invalidations += apply_scenes_changed(project)
    await session.commit()
    for line_id in moved_line_ids:
        await storage.remove_dir(line_dir_path(project.id, scene.id, line_id))
    return project, scene, new_scene, invalidations


async def merge_next_scene(
    session: AsyncSession, scene_id: uuid.UUID, *, storage: LocalStorage
) -> tuple[Project, Scene, list[Invalidation]]:
    """Join the next scene into this one and delete it with its media.

    Narration: its text is appended (this scene's script goes to review, its audio to
    draft). Episodes: its lines are appended as new lines without audio (at most
    MAX_LINES_PER_SCENE in all) and its characters join the ones this scene shows.
    """
    project, scene = await get_scene(session, scene_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    index = project.scenes.index(scene)
    if index == len(project.scenes) - 1:
        raise InvalidTransitionError(
            "The last scene has no next scene to merge.", {"scene_id": str(scene.id)}
        )
    following = project.scenes[index + 1]
    _check_not_generating(following)
    if project.is_cartoon:
        if len(scene.lines) + len(following.lines) > MAX_LINES_PER_SCENE:
            raise InvalidTransitionError(
                f"A scene has at most {MAX_LINES_PER_SCENE} lines.", {"scene_id": str(scene.id)}
            )
        characters = scene.character_ids + [
            character_id
            for character_id in following.character_ids
            if character_id not in scene.character_ids
        ]
        invalidations = apply_scene_edit(
            project,
            scene,
            is_narration_changed=False,
            is_image_prompt_changed=False,
            is_characters_changed=characters != scene.character_ids,
        )
        _set_character_links(scene, characters[:MAX_CAST_PER_EPISODE])
        for line in following.lines:
            scene.lines.append(_copy_line(line, len(scene.lines)))
        invalidations += apply_lines_changed(project, scene)
    else:
        invalidations = apply_scene_edit(
            project, scene, is_narration_changed=True, is_image_prompt_changed=False
        )
        scene.narration = f"{scene.narration.strip()} {following.narration.strip()}".strip()
    following_id = following.id
    project.scenes.remove(following)
    _renumber(project)
    await session.flush()
    invalidations += apply_scenes_changed(project)
    await session.commit()
    for relative_dir in scene_dir_paths(project.id, following_id):
        await storage.remove_dir(relative_dir)
    return project, scene, invalidations


async def approve_script(session: AsyncSession, scene_id: uuid.UUID) -> tuple[Project, Scene]:
    project, scene = await get_scene(session, scene_id, for_update=True)
    await check_no_script_job(session, project)
    approve_scene_script(project, scene)
    await session.commit()
    return project, scene


async def approve_project_script(session: AsyncSession, project_id: uuid.UUID) -> Project:
    """Approve every scene script that is not approved yet."""
    project = await get_project(session, project_id, for_update=True)
    await check_no_script_job(session, project)
    if not project.scenes:
        raise InvalidTransitionError("The project has no scenes.", {"project_id": str(project.id)})
    if all(scene.script_status is ContentStatus.approved for scene in project.scenes):
        raise InvalidTransitionError(
            "Every scene script is already approved.", {"project_id": str(project.id)}
        )
    approve_all_scripts(project)
    await session.commit()
    return project
