"""Dialogue lines of episode scenes: add, edit, reorder, delete.

Each function locks the project, validates through the state machine, and commits. The
dialogue is script text: changing it sends the scene script back to review.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, TtsProviderName
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import InvalidInputError, InvalidTransitionError
from app.providers.base import MAX_LINES_PER_SCENE
from app.services.project_loading import get_line, get_scene
from app.services.project_settings import check_episode, effective_settings
from app.services.script_service import check_no_script_job
from app.services.state_machine import (
    Invalidation,
    apply_line_edit,
    apply_lines_changed,
    check_scenes_can_change,
)
from app.storage.local import LocalStorage, line_dir_path


def check_speaker(project: Project, character_id: uuid.UUID | None) -> None:
    """422 unless the speaker is the narrator (None) or a member of the episode's cast."""
    if character_id is None:
        return
    if all(character.id != character_id for character in project.cast):
        raise InvalidInputError(
            "The speaker is not in the episode's cast.",
            {"character_id": str(character_id)},
        )


def _check_position(position: int, line_count: int) -> None:
    if not 0 <= position < line_count:
        raise InvalidInputError(
            f"Position must be between 0 and {line_count - 1}.",
            {"position": position, "line_count": line_count},
        )


def _renumber(scene: Scene) -> None:
    for position, line in enumerate(scene.lines):
        line.position = position


async def add_line(
    session: AsyncSession,
    scene_id: uuid.UUID,
    *,
    character_id: uuid.UUID | None,
    text: str,
    style: str,
    position: int | None,
    audio_tags: Sequence[str] = (),
) -> tuple[Project, Scene, DialogueLine, list[Invalidation]]:
    """Insert a line at `position` (default: last); the scene script goes back to review."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    check_episode(project)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    if len(scene.lines) >= MAX_LINES_PER_SCENE:
        raise InvalidTransitionError(
            f"A scene has at most {MAX_LINES_PER_SCENE} lines.", {"scene_id": str(scene.id)}
        )
    check_speaker(project, character_id)
    if position is None:
        position = len(scene.lines)
    _check_position(position, len(scene.lines) + 1)

    line = DialogueLine(
        position=position,
        character_id=character_id,
        text=text,
        style=style,
        audio_tags=_unique(audio_tags),
        audio_assets=[],
        current_audio=None,
    )
    scene.lines.insert(position, line)
    _renumber(scene)
    await session.flush()
    invalidations = apply_lines_changed(project, scene)
    await session.commit()
    return project, scene, line, invalidations


async def update_line(
    session: AsyncSession,
    line_id: uuid.UUID,
    *,
    text: str | None,
    style: str | None,
    is_speaker_set: bool,
    character_id: uuid.UUID | None,
    position: int | None,
    audio_tags: Sequence[str] | None = None,
) -> tuple[Project, Scene, DialogueLine, list[Invalidation]]:
    """Edit text / style / speaker / audio tags and/or move the line; returns what became
    stale.

    `is_speaker_set` tells an explicit `character_id: null` (the narrator) from no change.
    M28: new audio tags make the line audio draft only where they are heard (an ElevenLabs
    series), like a new style.
    """
    project, scene, line = await get_line(session, line_id, for_update=True)
    await check_no_script_job(session, project)
    is_text_changed = text is not None and text != line.text
    is_style_changed = style is not None and style != line.style
    new_tags = _unique(audio_tags) if audio_tags is not None else None
    is_tags_changed = new_tags is not None and new_tags != list(line.audio_tags)
    is_tags_heard = effective_settings(project).tts_provider is TtsProviderName.elevenlabs
    is_speaker_changed = is_speaker_set and character_id != line.character_id
    if is_speaker_changed:
        check_speaker(project, character_id)
    new_position = position if position is not None and position != line.position else None
    if new_position is not None:
        _check_position(new_position, len(scene.lines))
        check_scenes_can_change(project)

    invalidations = apply_line_edit(
        project,
        scene,
        line,
        is_text_changed=is_text_changed,
        is_speaker_changed=is_speaker_changed,
        is_style_changed=is_style_changed or (is_tags_changed and is_tags_heard),
    )
    if new_tags is not None and is_tags_changed:
        line.audio_tags = new_tags
    if text is not None and is_text_changed:
        line.text = text
    if style is not None and is_style_changed:
        line.style = style
    if is_speaker_changed:
        line.character_id = character_id
    if new_position is not None:
        others = [other for other in scene.lines if other is not line]
        others.insert(new_position, line)
        for index, other in enumerate(others):
            other.position = index
        scene.lines.sort(key=lambda other: other.position)
        await session.flush()
        invalidations += apply_lines_changed(project, scene)
    await session.commit()
    return project, scene, line, invalidations


async def delete_line(
    session: AsyncSession, line_id: uuid.UUID, *, storage: LocalStorage
) -> list[Invalidation]:
    """Remove the line, renumber the rest, and delete its audio folder."""
    project, scene, line = await get_line(session, line_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    audio = line.current_audio
    if audio is not None and audio.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The line's audio is being generated; wait until it finishes to delete it.",
            details={"line_id": str(line.id), "asset_id": str(audio.id)},
        )
    scene.lines.remove(line)
    _renumber(scene)
    await session.flush()
    invalidations = apply_lines_changed(project, scene)
    await session.commit()
    await storage.remove_dir(line_dir_path(project.id, scene.id, line_id))
    return invalidations


def _unique(tags: Sequence[str]) -> list[str]:
    """The tags in order, without repeats."""
    return list(dict.fromkeys(str(tag) for tag in tags))
