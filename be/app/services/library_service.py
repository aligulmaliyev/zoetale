"""The user's character library (M29, `plans/milestones/M29/M29-decisions.md`).

The library is one hidden series per user (`series.is_library`): its characters are
ordinary characters with their own style prompt, designed, voiced, and approved like any
series character. Using one in a series makes a **copy** (`copy_from_library`): drawn again
in the series' style from the library views, or with those views copied as they are. The copy
remembers which library views it used (`library_snapshot`), so the series can tell when the
library changed and update explicitly (`update_from_library`). `save_to_library` copies a
series character the other way.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CharacterView, ContentStatus, LibraryLook, TtsProviderName
from app.db.models.asset import CharacterDesignAsset
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.series import Series
from app.errors import InvalidInputError, InvalidTransitionError
from app.providers.gemini_voices import PREBUILT_VOICES
from app.services import character_service
from app.services.asset_versions import start_new_version
from app.services.design_description import needs_description, queue_description_if_needed
from app.services.library_snapshots import library_views, snapshot_of
from app.services.ownership import only_visible
from app.services.project_loading import get_character, get_series_scope
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    SeriesScope,
    check_character_design_can_change,
    set_asset_status,
)
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, character_design_path, mime_type_for_path

LIBRARY_TITLE = "Character library"
# A full-body front view fits a portrait frame.
LIBRARY_ASPECT_RATIO = "9:16"
# Never used to speak (the library has no episodes), but a series needs a narrator.
_LIBRARY_EPISODE_SECONDS = 60


async def find_library(session: AsyncSession, owner_id: uuid.UUID) -> Series | None:
    statement = only_visible(
        select(Series).where(Series.owner_id == owner_id, Series.is_library), Series.owner_id
    )
    return await session.scalar(statement)


async def get_or_create_library(
    session: AsyncSession, *, owner_id: uuid.UUID, language: str, narrator_voice: str
) -> Series:
    """The user's library, created (and committed) when it does not exist yet."""
    existing = await find_library(session, owner_id)
    if existing is not None:
        return existing
    library = Series(
        owner_id=owner_id,
        is_library=True,
        title=LIBRARY_TITLE,
        language=language,
        aspect_ratio=LIBRARY_ASPECT_RATIO,
        style_prompt="",
        tts_provider=TtsProviderName.gemini,
        voice_name=narrator_voice,
        target_episode_duration_seconds=_LIBRARY_EPISODE_SECONDS,
        characters=[],
        style_images=[],
        music_tracks=[],
    )
    session.add(library)
    try:
        await session.commit()
    except IntegrityError:
        # Created by a parallel request (one library per user): use that one.
        await session.rollback()
        found = await find_library(session, owner_id)
        if found is None:
            raise
        return found
    return library


async def _library_source(session: AsyncSession, character_id: uuid.UUID) -> Character:
    """A library character of the user with an approved main design (404, 422, 409)."""
    library_scope, source = await get_character(session, character_id)
    if not library_scope.series.is_library:
        raise InvalidInputError(
            "That character is not in your character library.",
            {"library_character_id": str(character_id)},
        )
    if not library_views(source) or library_views(source)[0].view is not CharacterView.main:
        raise InvalidTransitionError(
            "Approve the library character's main design first.",
            {"library_character_id": str(character_id)},
        )
    return source


def _is_shared_voice(voice: str) -> bool:
    """A voice two characters may share. A Voice Design voice is never shared: releasing it
    for one character would delete it on Google under the other."""
    return not voice.startswith(("voice_", "voicekey_"))


async def _voice_for(series: Series, voice: str, tts_providers: TtsProviders) -> str:
    speaker = tts_providers.provider(series.tts_provider)
    if speaker.is_valid_voice(voice) and _is_shared_voice(voice):
        return voice
    return await character_service.default_voice(series, tts_providers)


async def _copy_views(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    views: Sequence[CharacterDesignAsset],
    storage: LocalStorage,
    *,
    is_approved: bool,
) -> None:
    """Each view as a new version of `character` sharing the same file (a hard link):
    `pending_approval`, or `approved` when the copy keeps an approval it already had."""
    for source in views:
        if source.file_path is None:
            continue
        check_character_design_can_change(scope, character, source.view)
        asset = CharacterDesignAsset(
            view=source.view,
            prompt_snapshot=source.prompt_snapshot,
            # The same file as that version (a copy, not a reference sent to a model).
            reference_snapshot=[{"type": "copied_design", "id": str(source.id)}],
        )
        asset = await start_new_version(session, scope, character, asset)
        path = character_design_path(
            scope.series.id,
            character.id,
            source.view.value,
            asset.version,
            mime_type_for_path(source.file_path),
        )
        await storage.share_file(source.file_path, path)
        asset.file_path = path
        set_asset_status(scope, asset, ContentStatus.pending_approval)
        if is_approved:
            set_asset_status(scope, asset, ContentStatus.approved)


async def _apply_look(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    source: Character,
    look: LibraryLook,
    *,
    storage: LocalStorage,
    estimator: CostEstimator,
) -> list[Job]:
    views = library_views(source)
    character.library_character_id = source.id
    character.library_snapshot = snapshot_of(views)
    if look is LibraryLook.library:
        await _copy_views(session, scope, character, views, storage, is_approved=False)
        return []
    # Drawn again in the series' style: the main design sends the library views (§8).
    asset = await character_service.start_design_version(
        session, scope, character, CharacterView.main
    )
    job = character_service.design_job(session, scope.series, asset)
    await reserve(session, scope.series, [job], estimator)
    return [job]


async def copy_from_library(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    library_character_id: uuid.UUID,
    look: LibraryLook,
    name: str | None,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
) -> tuple[SeriesScope, Character, list[Job]]:
    """A copy of a library character in the series; commits. 404 for another user's
    character, 422 for one outside the library or a name the series has, 409 without an
    approved main design or in a full series."""
    source = await _library_source(session, library_character_id)
    scope = await get_series_scope(session, series_id, for_update=True)
    if scope.series.is_library:
        raise InvalidInputError("Copy library characters into a series, not the library.")
    character = character_service.new_character(
        scope.series,
        name=name or source.name,
        personality=source.personality,
        visual_description=source.visual_description,
        voice_name=await _voice_for(scope.series, source.voice_name, tts_providers),
        voice_style=source.voice_style,
    )
    character.speech_pace = source.speech_pace
    await session.flush()
    jobs = await _apply_look(
        session, scope, character, source, look, storage=storage, estimator=estimator
    )
    # M34b: a library character without a look description gets one from its approved
    # main design (best effort; the copy gets its own once its main is approved).
    if needs_description(source):
        library = await session.get(Series, source.series_id)
        if library is not None:
            await queue_description_if_needed(session, library, source, estimator)
    await session.commit()
    return scope, character, jobs


async def update_from_library(
    session: AsyncSession,
    character_id: uuid.UUID,
    *,
    look: LibraryLook,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
) -> tuple[SeriesScope, Character, list[Job]]:
    """Take the library character's current views again ("Library version changed —
    update?"); commits. The new versions invalidate as any new design version does."""
    _, character = await get_character(session, character_id)
    if character.library_character_id is None:
        raise InvalidTransitionError(
            "This character was not copied from the library, or its library character is gone.",
            {"character_id": str(character_id)},
        )
    source = await _library_source(session, character.library_character_id)
    scope, character = await get_character(session, character_id, for_update=True)
    jobs = await _apply_look(
        session, scope, character, source, look, storage=storage, estimator=estimator
    )
    await session.commit()
    return scope, character, jobs


async def save_to_library(
    session: AsyncSession,
    character_id: uuid.UUID,
    *,
    owner_id: uuid.UUID,
    name: str | None,
    narrator_voice: str,
    max_characters: int,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
) -> tuple[SeriesScope, Character]:
    """A library copy of a series character, its approved views kept approved; commits.
    409 without an approved main design or in a full library, 422 for a taken name. M34b:
    a copy without a look description queues one (best effort)."""
    series_scope, source = await get_character(session, character_id)
    if series_scope.series.is_library:
        raise InvalidInputError("This character is already in your library.")
    views = library_views(source)
    if not views or views[0].view is not CharacterView.main:
        raise InvalidTransitionError(
            "Approve the main design before saving the character to your library.",
            {"character_id": str(character_id)},
        )
    style_prompt, language = series_scope.series.style_prompt, series_scope.series.language
    library = await get_or_create_library(
        session, owner_id=owner_id, language=language, narrator_voice=narrator_voice
    )
    # Loaded again: creating the library may have rolled back (a parallel request).
    scope = await get_series_scope(session, library.id, for_update=True)
    _, source = await get_character(session, character_id)
    views = library_views(source)
    voice = source.voice_name if source.voice_name in PREBUILT_VOICES else None
    character = character_service.new_character(
        scope.series,
        name=name or source.name,
        personality=source.personality,
        visual_description=source.visual_description,
        voice_name=voice or await character_service.default_voice(scope.series, tts_providers),
        voice_style=source.voice_style,
        style_prompt=style_prompt,
        max_characters=max_characters,
    )
    character.speech_pace = source.speech_pace
    await session.flush()
    await _copy_views(session, scope, character, views, storage, is_approved=True)
    await session.flush()
    await queue_description_if_needed(session, scope.series, character, estimator)
    await session.commit()
    return scope, character


@dataclass(frozen=True)
class SeriesCopy:
    character_id: uuid.UUID
    name: str
    series_id: uuid.UUID
    series_title: str


@dataclass(frozen=True)
class CharacterUsage:
    """M34: the series copies of a library character and the narration projects casting
    it (both empty for a series character)."""

    series_copies: list[SeriesCopy]
    narration_projects: list[Project]


async def character_usage(session: AsyncSession, character_id: uuid.UUID) -> CharacterUsage:
    """M34: where a library character is used, only the owner's rows; another user's
    character is 404."""
    _, character = await get_character(session, character_id)
    copies = list(
        await session.scalars(
            only_visible(
                select(Character)
                .join(Series, Series.id == Character.series_id)
                .where(
                    Character.library_character_id == character.id,
                    Series.is_library.is_(False),
                )
                .order_by(Character.name),
                Series.owner_id,
            )
        )
    )
    series_by_id = {
        series.id: series
        for series in await session.scalars(
            only_visible(
                select(Series).where(Series.id.in_([copy.series_id for copy in copies])),
                Series.owner_id,
            )
        )
    }
    projects = list(
        await session.scalars(
            only_visible(
                select(Project)
                .join(ProjectCharacter, ProjectCharacter.project_id == Project.id)
                .where(ProjectCharacter.character_id == character.id)
                .order_by(Project.created_at.desc()),
                Project.owner_id,
            )
        )
    )
    return CharacterUsage(
        series_copies=[
            SeriesCopy(
                character_id=copy.id,
                name=copy.name,
                series_id=copy.series_id,
                series_title=series_by_id[copy.series_id].title,
            )
            for copy in sorted(copies, key=lambda item: series_by_id[item.series_id].title)
        ],
        narration_projects=projects,
    )
