"""Locations of a series: places its episodes keep coming back to.

A location's image is uploaded or saved from an approved scene image; an episode scene set
in it sends that image (and the location's description) with its image generation. Not
versioned and not approved: a change applies to generations started afterwards.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.db.models.location import Location
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.errors import (
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
    PayloadTooLargeError,
)
from app.services import storage_usage
from app.services.ownership import only_visible
from app.services.project_loading import get_series
from app.storage.local import LocalStorage, detect_image_mime_type, location_image_path

MAX_LOCATIONS_PER_SERIES = 20
DEFAULT_MAX_BYTES = 10 * 1024 * 1024


def _check_new(series: Series, name: str, *, location_id: uuid.UUID | None = None) -> None:
    """422 for a name the series already uses (ignoring case)."""
    taken = {item.name.strip().casefold() for item in series.locations if item.id != location_id}
    if name.strip().casefold() in taken:
        raise InvalidInputError(
            f"The series already has a location named '{name.strip()}'.", {"name": name}
        )


def _check_room(series: Series) -> None:
    if len(series.locations) >= MAX_LOCATIONS_PER_SERIES:
        raise InvalidTransitionError(
            f"A series has at most {MAX_LOCATIONS_PER_SERIES} locations.",
            {"series_id": str(series.id)},
        )


async def _create(
    session: AsyncSession,
    series: Series,
    *,
    name: str,
    description: str,
    data: bytes,
    mime_type: str,
    storage: LocalStorage,
) -> Location:
    location = Location(
        id=uuid.uuid4(),
        series_id=series.id,
        position=len(series.locations),
        name=name.strip(),
        description=description.strip(),
        mime_type=mime_type,
        file_path="",
    )
    location.file_path = location_image_path(series.id, location.id, mime_type)
    await storage.write_bytes(location.file_path, data)
    try:
        await storage_usage.reserve_upload(session, storage, series.owner_id, len(data))
        series.locations.append(location)
        await session.commit()
    except BaseException:
        await storage.remove_file(location.file_path)
        raise
    return location


async def add_location(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    name: str,
    description: str,
    data: bytes,
    storage: LocalStorage,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Location:
    """A location from an uploaded image (PNG, JPEG, or WEBP, detected from the content:
    422 otherwise; 413 over `max_bytes`; 409 when the series is full)."""
    if len(data) > max_bytes:
        raise PayloadTooLargeError(
            f"A location image is at most {max_bytes // (1024 * 1024)} MB.",
            {"max_bytes": max_bytes, "bytes": len(data)},
        )
    mime_type = detect_image_mime_type(data)
    if mime_type is None:
        raise InvalidInputError(
            "A location image must be a PNG, JPEG, or WEBP file.", {"bytes": len(data)}
        )
    series = await get_series(session, series_id, for_update=True)
    _check_room(series)
    _check_new(series, name)
    return await _create(
        session,
        series,
        name=name,
        description=description,
        data=data,
        mime_type=mime_type,
        storage=storage,
    )


async def add_location_from_scene(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    name: str,
    description: str,
    scene_id: uuid.UUID,
    storage: LocalStorage,
) -> Location:
    """A location from the approved current image of one of the series' episode scenes
    (422 for a scene of another series, 409 for a scene without an approved image)."""
    series = await get_series(session, series_id, for_update=True)
    scene = await session.scalar(
        select(Scene)
        .join(Project, Project.id == Scene.project_id)
        .where(Scene.id == scene_id, Project.series_id == series.id)
    )
    if scene is None:
        raise InvalidInputError(
            "The scene is not a scene of this series.", {"scene_id": str(scene_id)}
        )
    image = scene.current_image
    if image is None or image.status is not ContentStatus.approved or image.file_path is None:
        raise InvalidTransitionError(
            "Approve the scene's image before saving it as a location.",
            {"scene_id": str(scene_id)},
        )
    _check_room(series)
    _check_new(series, name)
    data = await storage.read_bytes(image.file_path)
    mime_type = detect_image_mime_type(data) or "image/png"
    return await _create(
        session,
        series,
        name=name,
        description=description,
        data=data,
        mime_type=mime_type,
        storage=storage,
    )


async def get_location(
    session: AsyncSession, location_id: uuid.UUID, *, for_update: bool = False
) -> tuple[Series, Location]:
    """The location and its series (another user's is not found, like a missing one)."""
    series_id = await session.scalar(
        only_visible(
            select(Location.series_id)
            .join(Series, Series.id == Location.series_id)
            .where(Location.id == location_id),
            Series.owner_id,
        )
    )
    if series_id is None:
        raise NotFoundError("Location not found.", {"location_id": str(location_id)})
    series = await get_series(session, series_id, for_update=for_update)
    location = next((item for item in series.locations if item.id == location_id), None)
    if location is None:
        raise NotFoundError("Location not found.", {"location_id": str(location_id)})
    return series, location


async def update_location(
    session: AsyncSession,
    location_id: uuid.UUID,
    *,
    name: str | None,
    description: str | None,
) -> Location:
    """Rename or redescribe; applies to image generations started afterwards."""
    series, location = await get_location(session, location_id, for_update=True)
    if name is not None:
        _check_new(series, name, location_id=location.id)
        location.name = name.strip()
    if description is not None:
        location.description = description.strip()
    await session.commit()
    return location


async def delete_location(
    session: AsyncSession, location_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete a location and its image; 409 while a scene is set in it."""
    series, location = await get_location(session, location_id, for_update=True)
    used_by = await session.scalar(
        select(Scene.id).where(Scene.location_id == location.id).limit(1)
    )
    if used_by is not None:
        raise InvalidTransitionError(
            "A scene is set in this location; choose another location there first.",
            {"location_id": str(location.id), "scene_id": str(used_by)},
        )
    file_path = location.file_path
    series.locations.remove(location)
    for position, other in enumerate(series.locations):
        other.position = position
    await session.commit()
    await storage.remove_file(file_path)
