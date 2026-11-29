import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse, Response

from app.api.deps import SessionDep, StorageDep
from app.errors import NotFoundError
from app.schemas.job import JobRead
from app.schemas.short import ShortCreate, ShortList, ShortRead
from app.services import short_service
from app.services.project_loading import get_project

projects_router = APIRouter(prefix="/projects", tags=["shorts"])
router = APIRouter(prefix="/shorts", tags=["shorts"])


@projects_router.post("/{project_id}/shorts", status_code=status.HTTP_202_ACCEPTED)
async def create_short(project_id: uuid.UUID, body: ShortCreate, session: SessionDep) -> JobRead:
    """Cut a vertical short (9:16) of chosen scenes from the finished render, with
    word-by-word captions (free). 409 without a render that recorded its scene timeline."""
    project = await get_project(session, project_id, for_update=True)
    job = await short_service.queue_short(
        session,
        project,
        scene_ids=body.scene_ids,
        framing=body.framing,
        has_captions=body.has_captions,
    )
    return JobRead.model_validate(job)


@projects_router.get("/{project_id}/shorts")
async def list_shorts(project_id: uuid.UUID, session: SessionDep) -> ShortList:
    shorts = await short_service.list_shorts(session, project_id)
    return ShortList(shorts=[ShortRead.from_model(short) for short in shorts])


@router.delete("/{short_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_short(short_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    await short_service.delete_short(session, short_id, storage=storage)


@router.get(
    "/{short_id}/file", response_class=FileResponse, responses={200: {"content": {"video/mp4": {}}}}
)
async def read_short(
    short_id: uuid.UUID,
    session: SessionDep,
    storage: StorageDep,
    download: Annotated[bool, Query()] = False,
) -> Response:
    """The short's MP4 (supports Range); `download=true` sends it as an attachment."""
    _, short = await short_service.get_short(session, short_id)
    if short.file_path is None:
        raise NotFoundError("The short is not ready yet.", {"short_id": str(short_id)})
    return storage.file_response(
        short.file_path,
        media_type="video/mp4",
        filename=f"short-{short.id}.mp4" if download else None,
    )
