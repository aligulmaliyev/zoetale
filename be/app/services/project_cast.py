"""The cast of a project.

An episode casts characters of its series (`episode_service`). M34: a narration project
casts up to `MAX_NARRATION_CAST` characters of its owner's library (`project_characters`).
They are visual only: no lines, no voice, no copy. Its scene images send their approved
design views as references. M34b: each has a `look`, its identity drawn in the project's
style (the default when the project has a style prompt) or its library views' own style.
"""

import re
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CastLook, ProjectFormat
from app.db.models.character import Character
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.series import Series
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.providers.base import MAX_NARRATION_CAST
from app.services import episode_service
from app.services.character_service import has_approved_main
from app.services.ownership import only_visible
from app.services.project_loading import get_project
from app.services.script_service import check_no_script_job
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    apply_scene_images_change,
    check_scenes_can_change,
    scenes_with_character,
)
from app.services.voice_service import TtsProviders


async def find_library_character(
    session: AsyncSession, character_id: uuid.UUID, *, owner_id: uuid.UUID
) -> Character:
    """A character of `owner_id`'s library. 404 for another user's or a missing one; 422 for
    a character of a series (copy it into the library first)."""
    series_id = await session.scalar(
        only_visible(
            select(Character.series_id)
            .join(Series, Series.id == Character.series_id)
            .where(Character.id == character_id, Series.owner_id == owner_id),
            Series.owner_id,
        )
    )
    character = await session.get(Character, character_id) if series_id is not None else None
    series = await session.get(Series, series_id) if series_id is not None else None
    if character is None or series is None:
        raise NotFoundError("Character not found.", {"character_id": str(character_id)})
    if not series.is_library:
        raise InvalidInputError(
            "Only characters of your library can join a narration project.",
            {"character_id": str(character_id)},
        )
    return character


def check_can_join_narration_cast(character: Character) -> None:
    """409 unless the library character can be shown: its main design approved, not
    archived."""
    if character.archived_at is not None:
        raise InvalidTransitionError(
            f"{character.name} is archived; unarchive it in your library first.",
            details={"character_id": str(character.id)},
        )
    if not has_approved_main(character):
        raise InvalidTransitionError(
            f"{character.name} has no approved main design yet; approve it in your library.",
            details={"character_id": str(character.id)},
        )


def default_look(style_prompt: str | None) -> CastLook:
    """M34b: a new cast member is drawn in the project's style when it has one; without a
    style prompt there is no other style to draw it in."""
    return CastLook.project_style if (style_prompt or "").strip() else CastLook.library


async def library_cast_links(
    session: AsyncSession,
    character_ids: Sequence[uuid.UUID],
    *,
    owner_id: uuid.UUID,
    style_prompt: str = "",
) -> list[ProjectCharacter]:
    """The cast links of a new narration project (none to `MAX_NARRATION_CAST`), each
    character checked (404, 422, 409 as `add_cast_member`), each with the default look."""
    if len(set(character_ids)) != len(character_ids):
        raise InvalidInputError("Each character can be in the cast once.", {})
    _check_size(len(character_ids))
    links = []
    for position, character_id in enumerate(character_ids):
        character = await find_library_character(session, character_id, owner_id=owner_id)
        check_can_join_narration_cast(character)
        links.append(
            ProjectCharacter(
                character_id=character.id,
                character=character,
                position=position,
                look=default_look(style_prompt),
            )
        )
    return links


def _check_size(count: int) -> None:
    if count > MAX_NARRATION_CAST:
        raise InvalidTransitionError(
            f"A narration project shows at most {MAX_NARRATION_CAST} library characters.",
            details={"max_characters": MAX_NARRATION_CAST},
        )


async def _format_of(session: AsyncSession, project_id: uuid.UUID) -> ProjectFormat:
    """Read without a lock: an episode's change locks its series first (lock order)."""
    project_format = await session.scalar(
        only_visible(select(Project.format).where(Project.id == project_id), Project.owner_id)
    )
    if project_format is None:
        raise NotFoundError("Project not found.", {"project_id": str(project_id)})
    return project_format


async def add_cast_member(
    session: AsyncSession,
    project_id: uuid.UUID,
    character_id: uuid.UUID,
    *,
    tts_providers: TtsProviders,
    look: CastLook | None = None,
) -> None:
    """Add a character to the cast (last); nothing is invalidated.

    Episode: a ready character of its series (`episode_service.add_cast_member`).
    Narration (M34): a library character of the owner with an approved main design. 404
    for another user's, 422 for a series character, 409 for an archived one, one without
    an approved main, one already in the cast, a full cast, or while scenes cannot change
    (script job, render). M34b: `look` omitted is the default (`default_look`); an episode
    takes none (422).
    """
    if await _format_of(session, project_id) is ProjectFormat.cartoon:
        if look is not None:
            raise InvalidInputError(
                "An episode's cast is drawn in its series' style; it has no look to choose.",
                {"look": look.value},
            )
        await episode_service.add_cast_member(
            session, project_id, character_id, tts_providers=tts_providers
        )
        return
    project = await get_project(session, project_id, for_update=True)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    character = await find_library_character(session, character_id, owner_id=project.owner_id)
    if any(link.character_id == character.id for link in project.library_cast_links):
        raise InvalidTransitionError(
            f"{character.name} is already in the cast.", {"character_id": str(character.id)}
        )
    _check_size(len(project.library_cast_links) + 1)
    check_can_join_narration_cast(character)
    project.library_cast_links.append(
        ProjectCharacter(
            character_id=character.id,
            character=character,
            position=len(project.library_cast_links),
            look=look or default_look(project.style_prompt),
        )
    )
    await session.commit()


async def set_cast_look(
    session: AsyncSession, project_id: uuid.UUID, character_id: uuid.UUID, look: CastLook
) -> list[Invalidation]:
    """M34b: change how a narration cast member is drawn. The current images of the scenes
    that show it go to draft (reason `cast_look_changed`; their clips and the render with
    them). 422 for an episode, 404 for a character outside the cast; 409 while one of those
    images, their clips, or the render is generating. The same look changes nothing."""
    if await _format_of(session, project_id) is ProjectFormat.cartoon:
        episode = await get_project(session, project_id)
        if all(member.id != character_id for member in episode.cast):
            raise NotFoundError(
                "The character is not in the cast.",
                {"project_id": str(project_id), "character_id": str(character_id)},
            )
        raise InvalidInputError(
            "An episode's cast is drawn in its series' style; it has no look to choose.",
            {"project_id": str(project_id)},
        )
    project = await get_project(session, project_id, for_update=True)
    link = next(
        (item for item in project.library_cast_links if item.character_id == character_id), None
    )
    if link is None:
        raise NotFoundError(
            "The character is not in the cast.",
            {"project_id": str(project.id), "character_id": str(character_id)},
        )
    if link.look is look:
        return []
    invalidations = apply_scene_images_change(
        project,
        scenes_with_character(project, character_id),
        InvalidationReason.cast_look_changed,
    )
    link.look = look
    await session.commit()
    return invalidations


def replace_name(text: str, old: str, new: str) -> str:
    """`old` replaced by `new` as a whole word, ignoring case (pure)."""
    if not old.strip():
        return text
    pattern = re.compile(rf"(?<!\w){re.escape(old.strip())}(?!\w)", re.IGNORECASE)
    return pattern.sub(lambda _: new.strip(), text)


async def replace_cast_member(
    session: AsyncSession,
    project_id: uuid.UUID,
    character_id: uuid.UUID,
    *,
    with_character_id: uuid.UUID,
) -> list[Invalidation]:
    """M37: a narration cast member replaced by another library character. The new one
    takes its place, its look, and every scene showing it; the old name becomes the new
    one in every image prompt (whole word, ignoring case). The images of those scenes go
    to draft (reason `cast_replaced`). 422 for an episode; 404 for a character outside the
    cast or another user's; 409 as joining the cast, and while one of those images, their
    clips, the render, or a script job is running."""
    if await _format_of(session, project_id) is ProjectFormat.cartoon:
        episode = await get_project(session, project_id)
        if all(member.id != character_id for member in episode.cast):
            raise NotFoundError(
                "The character is not in the cast.",
                {"project_id": str(project_id), "character_id": str(character_id)},
            )
        raise InvalidInputError(
            "An episode's cast is replaced by editing its lines and scenes.",
            {"project_id": str(project_id)},
        )
    project = await get_project(session, project_id, for_update=True)
    link = next(
        (item for item in project.library_cast_links if item.character_id == character_id), None
    )
    if link is None:
        raise NotFoundError(
            "The character is not in the cast.",
            {"project_id": str(project.id), "character_id": str(character_id)},
        )
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    new = await find_library_character(session, with_character_id, owner_id=project.owner_id)
    if any(item.character_id == new.id for item in project.library_cast_links):
        raise InvalidTransitionError(
            f"{new.name} is already in the cast.", {"character_id": str(new.id)}
        )
    check_can_join_narration_cast(new)
    old_name = link.character.name
    prompts = {
        scene.id: replace_name(scene.image_prompt, old_name, new.name) for scene in project.scenes
    }
    affected = [
        scene
        for scene in project.scenes
        if character_id in scene.character_ids or prompts[scene.id] != scene.image_prompt
    ]
    invalidations = apply_scene_images_change(project, affected, InvalidationReason.cast_replaced)
    for scene in project.scenes:
        scene.image_prompt = prompts[scene.id]
        for scene_link in scene.character_links:
            if scene_link.character_id == character_id:
                scene_link.character_id = new.id
    link.character_id = new.id
    link.character = new
    await session.commit()
    return invalidations


async def remove_cast_member(
    session: AsyncSession, project_id: uuid.UUID, character_id: uuid.UUID
) -> None:
    """Remove a cast member; 409 while it is shown in a scene (episode: or speaks a line),
    while a script job runs, or while the render generates."""
    if await _format_of(session, project_id) is ProjectFormat.cartoon:
        await episode_service.remove_cast_member(session, project_id, character_id)
        return
    project = await get_project(session, project_id, for_update=True)
    link = next(
        (item for item in project.library_cast_links if item.character_id == character_id), None
    )
    if link is None:
        raise NotFoundError(
            "The character is not in the cast.",
            {"project_id": str(project.id), "character_id": str(character_id)},
        )
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    shown = scenes_with_character(project, character_id)
    if shown:
        raise InvalidTransitionError(
            "The character is shown in a scene; change those scenes first.",
            details={"scene_ids": [str(scene.id) for scene in shown]},
        )
    project.library_cast_links.remove(link)
    for position, other in enumerate(project.library_cast_links):
        other.position = position
    await session.commit()
