"""M38: deleting what a user made, with the space it frees (CLAUDE.md §5 "Deletion").

Every delete dialog states the space it frees: the bytes of the files that would really
disappear. A file kept by another hard link (a dubbed copy, a library copy "as is", a
continued clip's segments) stays on disk, so only files with one link are counted, each
inode once.

Bulk delete runs each item's own single delete (its rules, its 409s) in its own
transaction; an item that cannot be deleted now is reported in `skipped` and the others go
on. Items run children first (shorts, compilations, tracks, locations, projects, characters,
then series), so a series and one of its episodes in one request both go.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType
from app.db.models.episode_character import EpisodeCharacter
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.publish_kit import PublishKit
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.errors import AppError, InvalidTransitionError, NotFoundError
from app.schemas.deletion import (
    DeletionPreview,
    DeletionPreviewItem,
    DeletionRef,
    DeletionResult,
    DeletionSkipped,
    DeletionType,
)
from app.services import (
    character_service,
    export_service,
    location_service,
    music_service,
    project_service,
    series_service,
    short_service,
    storage_usage,
)
from app.services.character_service import narration_casts_of
from app.services.export_service import has_active_export_job
from app.services.job_service import ACTIVE_JOB_STATUSES, has_active_job, has_active_job_in_series
from app.services.music_service import TRACK_FIELDS
from app.services.ownership import current_owner_id
from app.services.project_loading import get_character, get_project, get_series
from app.storage.local import (
    LocalStorage,
    character_dir_path,
    compilation_dir_path,
    project_dir_path,
    series_dir_path,
    user_dir_path,
)

logger = logging.getLogger(__name__)

MAX_ITEMS = 50
# Children before their parents (see the module docstring).
_ORDER: tuple[DeletionType, ...] = (
    "short",
    "compilation",
    "music_track",
    "location",
    "thumbnails",
    "publish_kit",
    "voice_samples",
    "project",
    "character",
    "series",
)


# --- Sizes ---------------------------------------------------------------------------------------


async def freed_bytes(
    storage: LocalStorage,
    relative_paths: Iterable[str | None],
    seen: set[Any] | None = None,
) -> int:
    """The bytes deleting these files and folders would free (files kept by another hard
    link not counted; each inode once, also across calls sharing `seen`)."""
    paths = [path for path in relative_paths if path]
    return await storage.freed_bytes(paths, seen if seen is not None else set())


# --- What each item is ---------------------------------------------------------------------------


@dataclass
class _Item:
    name: str
    paths: list[str | None]
    problem: str | None = None
    code: str | None = None


async def _describe(session: AsyncSession, ref: DeletionRef) -> _Item:
    """Name, files, and the problem a delete would hit now (raises NotFoundError)."""
    match ref.type:
        case "project":
            project = await get_project(session, ref.id)
            item = _Item(project.title, [project_dir_path(project.id)])
            if await has_active_job(session, project.id):
                item.problem = "The project has jobs in progress; wait until they finish."
            elif project.series_id is not None and await has_active_export_job(
                session, project.series_id
            ):
                item.problem = "The series is being exported; wait until it finishes."
            return item
        case "series":
            series = await get_series(session, ref.id)
            episode_ids = list(
                await session.scalars(select(Project.id).where(Project.series_id == series.id))
            )
            item = _Item(
                series.title,
                [series_dir_path(series.id), *(project_dir_path(id_) for id_ in episode_ids)],
            )
            if await narration_casts_of(session, [character.id for character in series.characters]):
                item.problem = "Characters of this library are in a narration project's cast."
            elif await has_active_job_in_series(session, series.id):
                item.problem = "The series has jobs in progress; wait until they finish."
            return item
        case "character":
            scope, character = await get_character(session, ref.id)
            item = _Item(character.name, [character_dir_path(scope.series.id, character.id)])
            in_episode = await session.scalar(
                select(EpisodeCharacter.id)
                .where(EpisodeCharacter.character_id == character.id)
                .limit(1)
            )
            if await narration_casts_of(session, [character.id]) or in_episode is not None:
                item.problem = "The character is in a cast; remove it there first, or archive it."
            elif any(
                asset.status is ContentStatus.generating for asset in character.current_designs
            ):
                item.problem = "A design view is being generated; wait until it finishes."
            return item
        case "short":
            project, short = await short_service.get_short(session, ref.id)
            item = _Item(project.title, [short.file_path])
            if short.status is ContentStatus.generating:
                item.problem = "Wait until the short is made."
            return item
        case "compilation":
            series, compilation = await export_service.get_compilation(session, ref.id)
            item = _Item(compilation.title, [compilation_dir_path(series.id, compilation.id)])
            render = compilation.current_render
            if render is not None and render.status is ContentStatus.generating:
                item.problem = "The compilation is being rendered; wait until it finishes."
            return item
        case "music_track":
            owner, track = await music_service.get_track(session, ref.id)
            item = _Item(track.title, [track.file_path])
            if track.status is ContentStatus.generating:
                item.problem = "The track is still being made."
            elif any(getattr(owner, name) == track.id for name in TRACK_FIELDS):
                item.problem = "It is played by default; pick another track first."
            elif isinstance(owner, Series):
                picked = await session.scalar(
                    select(Project.id)
                    .where(
                        Project.series_id == owner.id,
                        or_(*(getattr(Project, name) == track.id for name in TRACK_FIELDS)),
                    )
                    .limit(1)
                )
                if picked is not None:
                    item.problem = "An episode plays this track; pick another one there first."
            return item
        case "location":
            _, location = await location_service.get_location(session, ref.id)
            item = _Item(location.name, [location.file_path])
            used = await session.scalar(
                select(Scene.id).where(Scene.location_id == location.id).limit(1)
            )
            if used is not None:
                item.problem = "A scene is set in this location; choose another one there first."
            return item
        case "thumbnails":
            project = await get_project(session, ref.id)
            item = _Item(project.title, [_thumbnails_dir(project.id)])
            if await has_active_job(session, project.id, JobType.generate_thumbnail):
                item.problem = "A thumbnail is being drawn; wait until it finishes."
            return item
        case "publish_kit":
            project = await get_project(session, ref.id)
            kit = await session.scalar(
                select(PublishKit).where(PublishKit.project_id == project.id)
            )
            if kit is None:
                raise NotFoundError("Publish kit not found.", {"project_id": str(project.id)})
            item = _Item(project.title, [_thumbnails_dir(project.id)])
            if await _kit_is_busy(session, project.id):
                item.problem = "The kit or its thumbnail is being written; wait until it finishes."
            return item
        case "voice_samples":
            if ref.id != current_owner_id():
                raise NotFoundError("Not found.", {"id": str(ref.id)})
            item = _Item("Voice samples", [_voice_samples_dir(ref.id)])
            if await _has_active_sample_job(session, ref.id):
                item.problem = "A voice sample is being made; wait until it finishes."
            return item
    raise NotFoundError("Not found.", {"type": ref.type})  # pragma: no cover


def _thumbnails_dir(project_id: uuid.UUID) -> str:
    return f"{project_dir_path(project_id)}/thumbnails"


def _voice_samples_dir(user_id: uuid.UUID) -> str:
    return f"{user_dir_path(user_id)}/voice-samples"


async def _kit_is_busy(session: AsyncSession, project_id: uuid.UUID) -> bool:
    return await has_active_job(session, project_id, JobType.write_publish_kit) or (
        await has_active_job(session, project_id, JobType.generate_thumbnail)
    )


async def _has_active_sample_job(session: AsyncSession, user_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(Job.id)
        .where(
            Job.owner_id == user_id,
            Job.job_type == JobType.sample_voice,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .limit(1)
    )
    return found is not None


# --- Preview and delete --------------------------------------------------------------------------


def _ordered(items: list[DeletionRef]) -> list[DeletionRef]:
    unique = list(dict.fromkeys(items))
    return sorted(unique, key=lambda item: _ORDER.index(item.type))


async def preview(
    session: AsyncSession, items: list[DeletionRef], *, storage: LocalStorage
) -> DeletionPreview:
    """What deleting the items would do: each one's name, the space it frees, and the
    problem a delete would hit now (null when it can go)."""
    seen: set[Any] = set()
    rows: list[DeletionPreviewItem] = []
    for ref in _ordered(items):
        try:
            item = await _describe(session, ref)
        except NotFoundError as error:
            rows.append(
                DeletionPreviewItem(
                    type=ref.type, id=ref.id, name="", bytes=0, problem=str(error), code="not_found"
                )
            )
            continue
        rows.append(
            DeletionPreviewItem(
                type=ref.type,
                id=ref.id,
                name=item.name,
                bytes=await freed_bytes(storage, item.paths, seen),
                problem=item.problem,
                code="invalid_transition" if item.problem else None,
            )
        )
    return DeletionPreview(
        items=rows,
        total_bytes=sum(row.bytes for row in rows if row.problem is None),
    )


async def _delete_one(session: AsyncSession, ref: DeletionRef, storage: LocalStorage) -> None:
    deleters: dict[DeletionType, Callable[[], Awaitable[None]]] = {
        "project": lambda: project_service.delete_project(session, ref.id, storage=storage),
        "series": lambda: series_service.delete_series(session, ref.id, storage=storage),
        "character": lambda: character_service.delete_character(session, ref.id, storage=storage),
        "short": lambda: short_service.delete_short(session, ref.id, storage=storage),
        "compilation": lambda: export_service.delete_compilation(session, ref.id, storage=storage),
        "music_track": lambda: music_service.delete_track(session, ref.id, storage=storage),
        "location": lambda: location_service.delete_location(session, ref.id, storage=storage),
        "thumbnails": lambda: delete_thumbnails(session, ref.id, storage=storage),
        "publish_kit": lambda: delete_publish_kit(session, ref.id, storage=storage),
        "voice_samples": lambda: delete_voice_samples(session, ref.id, storage=storage),
    }
    await deleters[ref.type]()


async def delete_items(
    session: AsyncSession, items: list[DeletionRef], *, storage: LocalStorage
) -> DeletionResult:
    """Delete each item with its own single delete; one that cannot go now is skipped with
    why (its 404 or 409), and the rest go on."""
    seen: set[Any] = set()
    deleted: list[DeletionRef] = []
    skipped: list[DeletionSkipped] = []
    freed = 0
    for ref in _ordered(items):
        name = ""
        try:
            item = await _describe(session, ref)
            name = item.name
            size = await freed_bytes(storage, item.paths, seen)
            await _delete_one(session, ref, storage)
        except (InvalidTransitionError, NotFoundError) as error:
            await session.rollback()
            skipped.append(
                DeletionSkipped(
                    type=ref.type, id=ref.id, name=name, code=error.code, reason=str(error)
                )
            )
            continue
        except AppError:
            await session.rollback()
            raise
        deleted.append(ref)
        freed += size
    owner_id = current_owner_id()
    if deleted and owner_id is not None:
        await storage_usage.mark_stale(session, owner_id)
        await session.commit()
    logger.info("Bulk delete: %d deleted, %d skipped", len(deleted), len(skipped))
    return DeletionResult(deleted=deleted, skipped=skipped, freed_bytes=freed)


# --- Thumbnails, publish kits, voice samples -----------------------------------------------------


async def delete_thumbnails(
    session: AsyncSession, project_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Every thumbnail file of the project; commits. 409 while one is being drawn."""
    project = await get_project(session, project_id, for_update=True)
    if await has_active_job(session, project.id, JobType.generate_thumbnail):
        raise InvalidTransitionError(
            "A thumbnail is being drawn; wait until it finishes.",
            details={"project_id": str(project.id)},
        )
    kit = await session.scalar(select(PublishKit).where(PublishKit.project_id == project.id))
    if kit is not None:
        kit.thumbnail_path = None
    await session.commit()
    await storage.remove_dir(_thumbnails_dir(project.id))


async def delete_publish_kit(
    session: AsyncSession, project_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """The kit (title, description, tags, chapters) and its thumbnails; commits. 404 when
    there is none, 409 while it or its thumbnail is being written."""
    project = await get_project(session, project_id, for_update=True)
    kit = await session.scalar(select(PublishKit).where(PublishKit.project_id == project.id))
    if kit is None:
        raise NotFoundError("Publish kit not found.", {"project_id": str(project.id)})
    if await _kit_is_busy(session, project.id):
        raise InvalidTransitionError(
            "The kit or its thumbnail is being written; wait until it finishes.",
            details={"project_id": str(project.id)},
        )
    await session.delete(kit)
    await session.commit()
    await storage.remove_dir(_thumbnails_dir(project.id))


async def voice_samples_bytes(storage: LocalStorage, user_id: uuid.UUID) -> int:
    return await freed_bytes(storage, [_voice_samples_dir(user_id)])


async def delete_voice_samples(
    session: AsyncSession, user_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """The user's stored voice samples (made again on the next play); 409 while one is
    being made."""
    if user_id != current_owner_id():
        raise NotFoundError("Not found.", {"id": str(user_id)})
    if await _has_active_sample_job(session, user_id):
        raise InvalidTransitionError("A voice sample is being made; wait until it finishes.")
    await storage.remove_dir(_voice_samples_dir(user_id))
    await storage_usage.mark_stale(session, user_id)
    await session.commit()
