"""Episodes of a series: create with a cast, change the cast, reopen a completed episode.

Changes that depend on the characters' readiness lock the series before the episode (see
`project_loading` for the lock order), validate, and commit.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, MusicMode, ProjectFormat, ProjectStage
from app.db.models.asset import ImageAsset, LineAudioAsset, VideoClipAsset
from app.db.models.character import Character
from app.db.models.episode_character import EpisodeCharacter
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.providers.base import MAX_CAST_PER_EPISODE
from app.services.character_service import check_can_join_cast
from app.services.export_service import invalidate_compilations_of
from app.services.project_loading import get_episode_with_series, get_series
from app.services.script_service import check_no_script_job
from app.services.state_machine import (
    Invalidation,
    apply_reopen,
    check_scenes_can_change,
    lines_of_character,
    scenes_with_character,
)
from app.services.storyboard_service import DEFAULT_MAX_CHARACTER_REFERENCES, reference_views_for
from app.services.voice_service import TtsProviders
from app.services.voiceover_service import voice_for


def _series_character(series: Series, character_id: uuid.UUID) -> Character:
    character = next((item for item in series.characters if item.id == character_id), None)
    if character is None:
        raise InvalidInputError(
            "The character does not belong to this series.",
            {"character_id": str(character_id), "series_id": str(series.id)},
        )
    return character


def _check_cast_size(count: int) -> None:
    if count > MAX_CAST_PER_EPISODE:
        raise InvalidTransitionError(
            f"An episode's cast has at most {MAX_CAST_PER_EPISODE} characters.",
            {"cast_size": count},
        )


async def create_episode(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    title: str,
    topic: str,
    character_ids: Sequence[uuid.UUID],
    target_duration_seconds: int | None,
    is_subtitles_enabled: bool | None,
    tts_providers: TtsProviders,
) -> Project:
    """An episode inheriting the series' standards, with a cast of ready characters (none:
    only the narrator speaks).

    422 for a repeated character or a character of another series; 409 for a character that
    is not ready or archived, or more than `MAX_CAST_PER_EPISODE` members.
    """
    series = await get_series(session, series_id, for_update=True)
    if series.is_library:
        raise InvalidTransitionError(
            "Your character library has no episodes; copy its characters into a series.",
            {"series_id": str(series_id)},
        )
    if len(set(character_ids)) != len(character_ids):
        raise InvalidInputError("Each character can be in the cast once.", {})
    _check_cast_size(len(character_ids))
    for character_id in character_ids:
        check_can_join_cast(_series_character(series, character_id), series, tts_providers)
    project = Project(
        # An episode belongs to its series' owner.
        owner_id=series.owner_id,
        title=title,
        topic=topic,
        format=ProjectFormat.cartoon,
        series=series,
        music_mode=MusicMode.series,
        target_duration_seconds=target_duration_seconds,
        is_subtitles_enabled=is_subtitles_enabled,
        scenes=[],
        cast_links=[
            EpisodeCharacter(character_id=character_id, position=position)
            for position, character_id in enumerate(character_ids)
        ],
        library_cast_links=[],
        render_assets=[],
        current_render=None,
    )
    session.add(project)
    await session.commit()
    return project


async def add_cast_member(
    session: AsyncSession,
    project_id: uuid.UUID,
    character_id: uuid.UUID,
    *,
    tts_providers: TtsProviders,
) -> Project:
    """Add a ready character of the series to the cast (last); nothing is invalidated.

    409 while scenes cannot change (script job, render, completed), for a member already
    in the cast, a character that is not ready or archived, or a full cast; 422 for another series'
    character.
    """
    series, project = await get_episode_with_series(session, project_id)
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    character = _series_character(series, character_id)
    if any(link.character_id == character.id for link in project.cast_links):
        raise InvalidTransitionError(
            f"{character.name} is already in the cast.", {"character_id": str(character.id)}
        )
    _check_cast_size(len(project.cast_links) + 1)
    check_can_join_cast(character, series, tts_providers)
    project.cast_links.append(
        EpisodeCharacter(character_id=character.id, position=len(project.cast_links))
    )
    await session.commit()
    return project


async def remove_cast_member(
    session: AsyncSession, project_id: uuid.UUID, character_id: uuid.UUID
) -> Project:
    """Remove a cast member; 409 while it speaks a line or is shown in a scene."""
    _, project = await get_episode_with_series(session, project_id)
    link = next((item for item in project.cast_links if item.character_id == character_id), None)
    if link is None:
        raise NotFoundError(
            "The character is not in the cast.",
            {"project_id": str(project.id), "character_id": str(character_id)},
        )
    await check_no_script_job(session, project)
    check_scenes_can_change(project)
    speaks = lines_of_character(project, character_id)
    shown = scenes_with_character(project, character_id)
    if speaks or shown:
        raise InvalidTransitionError(
            "The character still speaks or is shown in a scene; change those scenes first.",
            details={
                "line_ids": [str(line.id) for line in speaks],
                "scene_ids": [str(scene.id) for scene in shown],
            },
        )
    project.cast_links.remove(link)
    for position, other in enumerate(project.cast_links):
        other.position = position
    await session.commit()
    return project


def stale_since_completed(
    project: Project, *, max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES
) -> list[ImageAsset | LineAudioAsset | VideoClipAsset]:
    """The current images, line audio, and clips that no longer match what they would be
    made from now (pure): a scene image whose character design references differ from the
    current selection, a line audio whose text, voice, or style differ from its snapshot,
    or a clip that does not start from the scene's current image. A stale image takes its
    clip along (§5); a new audio length is checked when that audio is approved. Style
    images and prompts apply to later generations only, as in progress."""
    stale: list[ImageAsset | LineAudioAsset | VideoClipAsset] = []
    by_id = {character.id: character for character in project.cast}
    for scene in project.scenes:
        image = scene.current_image
        if image is not None:
            sent = [
                entry["id"]
                for entry in image.reference_snapshot
                if entry.get("type") == "character_design"
            ]
            expected = [
                str(asset.id)
                for selected in reference_views_for(
                    project, scene, max_references=max_character_references
                )
                if (asset := by_id[selected.character_id].current_design(selected.view)) is not None
            ]
            if sent != expected:
                stale.append(image)
        clip = scene.current_clip
        if clip is not None and (
            image is None
            or {"type": "scene_image", "id": str(image.id)} not in clip.reference_snapshot
        ):
            stale.append(clip)
        for line in scene.lines:
            audio = line.current_audio
            if audio is None:
                continue
            voice, style = voice_for(project, line)
            if (audio.prompt_snapshot, audio.voice_snapshot, audio.style_snapshot or None) != (
                line.text,
                voice,
                style,
            ):
                stale.append(audio)
    return stale


async def reopen_episode(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
) -> tuple[Project, list[Invalidation]]:
    """Reopen a completed episode: what changed since (character looks, voices) goes to
    draft, the render goes to draft, and the stage moves back (at least to `render`); the
    renders of the compilations it is in go to draft. 409 unless the episode is completed,
    or while one of those compilations is being rendered."""
    _, project = await get_episode_with_series(session, project_id)
    if project.stage is not ProjectStage.completed:
        raise InvalidTransitionError(
            "Only a completed episode can be reopened.", {"stage": project.stage.value}
        )
    await invalidate_compilations_of(session, project.id, check_only=True)
    stale = [
        asset
        for asset in stale_since_completed(
            project, max_character_references=max_character_references
        )
        if asset.status is ContentStatus.approved
    ]
    invalidations = apply_reopen(project, stale)
    invalidations += await invalidate_compilations_of(session, project.id)
    await session.commit()
    return project, invalidations
