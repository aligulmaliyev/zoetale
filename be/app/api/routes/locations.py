import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import FileResponse, Response

from app.api.deps import SessionDep, SettingsDep, StorageDep
from app.schemas.location import LocationFromScene, LocationRead, LocationUpdate
from app.services import location_service

series_router = APIRouter(prefix="/series", tags=["locations"])
router = APIRouter(prefix="/locations", tags=["locations"])


@series_router.post("/{series_id}/locations", status_code=status.HTTP_201_CREATED)
async def upload_location(
    series_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="PNG, JPEG, or WEBP; at most 10 MB.")],
    name: Annotated[str, Form(min_length=1, max_length=80)],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    description: Annotated[str, Form(max_length=1000)] = "",
) -> LocationRead:
    """A location from an uploaded image (type detected from the content: 422 otherwise;
    413 when too large; 409 when the series has the maximum; 422 for a taken name)."""
    data = await file.read(settings.style_image_max_bytes + 1)
    location = await location_service.add_location(
        session,
        series_id,
        name=name,
        description=description,
        data=data,
        storage=storage,
        max_bytes=settings.style_image_max_bytes,
    )
    return LocationRead.from_model(location)


@series_router.post("/{series_id}/locations/from-scene", status_code=status.HTTP_201_CREATED)
async def location_from_scene(
    series_id: uuid.UUID, body: LocationFromScene, session: SessionDep, storage: StorageDep
) -> LocationRead:
    """Save an episode scene's approved image as a location of the series."""
    location = await location_service.add_location_from_scene(
        session,
        series_id,
        name=body.name,
        description=body.description,
        scene_id=body.scene_id,
        storage=storage,
    )
    return LocationRead.from_model(location)


@router.patch("/{location_id}")
async def update_location(
    location_id: uuid.UUID, body: LocationUpdate, session: SessionDep
) -> LocationRead:
    """Rename or redescribe; applies to image generations started afterwards."""
    location = await location_service.update_location(
        session, location_id, name=body.name, description=body.description
    )
    return LocationRead.from_model(location)


@router.delete("/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_location(location_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    """Delete a location and its image (409 while a scene is set in it)."""
    await location_service.delete_location(session, location_id, storage=storage)


@router.get(
    "/{location_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}}},
)
async def read_location_image(
    location_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    _, location = await location_service.get_location(session, location_id)
    return storage.file_response(location.file_path, media_type=location.mime_type)
