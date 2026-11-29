import uuid

from fastapi import APIRouter, status
from fastapi.responses import FileResponse, Response

from app.api.deps import EstimatorDep, SessionDep, StorageDep
from app.errors import NotFoundError
from app.schemas.job import JobRead
from app.schemas.publish import PublishKitRead, PublishKitUpdate
from app.services import deletion_service, publish_service
from app.services.project_loading import get_project
from app.storage.local import mime_type_for_path

router = APIRouter(prefix="/projects", tags=["publish"])


@router.get("/{project_id}/publish-kit")
async def read_publish_kit(project_id: uuid.UUID, session: SessionDep) -> PublishKitRead:
    """The title, description, tags, chapters, and thumbnail (empty until written)."""
    kit = await publish_service.get_kit(session, project_id)
    return PublishKitRead.from_model(kit) if kit else PublishKitRead.empty(project_id)


@router.post("/{project_id}/publish-kit/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_publish_kit(
    project_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """Write the title, description, tags, and chapters from what the scenes say (a small
    paid text call); chapters need a render with its scene timeline."""
    project = await get_project(session, project_id, for_update=True)
    job = await publish_service.queue_kit(session, project, estimator=estimator)
    return JobRead.model_validate(job)


@router.patch("/{project_id}/publish-kit")
async def update_publish_kit(
    project_id: uuid.UUID, body: PublishKitUpdate, session: SessionDep
) -> PublishKitRead:
    kit = await publish_service.update_kit(
        session,
        project_id,
        title=body.title,
        description=body.description,
        tags=body.tags,
        chapters=body.chapter_dicts(),
    )
    return PublishKitRead.from_model(kit)


@router.post("/{project_id}/thumbnail/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_thumbnail(
    project_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """Draw a thumbnail with the title as large text, from the first scene's approved
    image (one paid image call)."""
    project = await get_project(session, project_id, for_update=True)
    job = await publish_service.queue_thumbnail(session, project, estimator=estimator)
    return JobRead.model_validate(job)


@router.get(
    "/{project_id}/thumbnail/file",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
async def read_thumbnail(
    project_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    kit = await publish_service.get_kit(session, project_id)
    if kit is None or kit.thumbnail_path is None:
        raise NotFoundError("No thumbnail yet.", {"project_id": str(project_id)})
    return storage.file_response(
        kit.thumbnail_path, media_type=mime_type_for_path(kit.thumbnail_path)
    )


@router.delete("/{project_id}/thumbnail", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thumbnails(
    project_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    """M38: every thumbnail of the project (409 while one is being drawn)."""
    await deletion_service.delete_thumbnails(session, project_id, storage=storage)


@router.delete("/{project_id}/publish-kit", status_code=status.HTTP_204_NO_CONTENT)
async def delete_publish_kit(
    project_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    """M38: the kit and its thumbnails (404 without one, 409 while it is being written)."""
    await deletion_service.delete_publish_kit(session, project_id, storage=storage)
