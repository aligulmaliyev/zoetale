import uuid

from fastapi import APIRouter, status
from fastapi.responses import FileResponse, Response

from app.api.deps import SessionDep, StorageDep
from app.schemas.export import (
    CompilationChangeRead,
    CompilationCreate,
    CompilationList,
    CompilationRead,
    CompilationUpdate,
)
from app.schemas.job import JobRead
from app.schemas.scene import invalidation_reads
from app.services import export_service

series_router = APIRouter(prefix="/series", tags=["export"])
compilations_router = APIRouter(prefix="/compilations", tags=["export"])


async def _compilation_read(session: SessionDep, compilation_id: uuid.UUID) -> CompilationRead:
    """Reload after a change so the response shows every server-side effect."""
    series, compilation = await export_service.get_compilation(session, compilation_id)
    episodes = await export_service.series_episodes(session, series.id)
    return CompilationRead.from_model(compilation, {episode.id: episode for episode in episodes})


@series_router.post("/{series_id}/exports/zip", status_code=status.HTTP_202_ACCEPTED)
async def export_series_zip(series_id: uuid.UUID, session: SessionDep) -> JobRead:
    """Queue a ZIP of every completed episode's approved render (`NN - Title.mp4`) and its
    subtitles (`.srt`), stored without compression. 409 when no episode is completed or
    another ZIP of the series is being made. The ZIP is deleted after 24 hours or when a
    newer one is made; `result.file_name` names it."""
    return JobRead.model_validate(await export_service.queue_series_zip(session, series_id))


@series_router.get(
    "/{series_id}/exports/{job_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
async def read_series_zip(
    series_id: uuid.UUID, job_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    """The ZIP of a succeeded export job, as an attachment; 404 once it was deleted."""
    export = await export_service.get_export_file(session, series_id, job_id, storage=storage)
    return storage.file_response(
        export.relative_path, media_type="application/zip", filename=export.download_name
    )


@series_router.get("/{series_id}/compilations")
async def list_compilations(series_id: uuid.UUID, session: SessionDep) -> CompilationList:
    compilations = await export_service.list_compilations(session, series_id)
    episodes = {
        episode.id: episode for episode in await export_service.series_episodes(session, series_id)
    }
    return CompilationList(
        compilations=[CompilationRead.from_model(item, episodes) for item in compilations]
    )


@series_router.post("/{series_id}/compilations", status_code=status.HTTP_201_CREATED)
async def create_compilation(
    series_id: uuid.UUID, body: CompilationCreate, session: SessionDep
) -> CompilationRead:
    """Completed episodes of the series in the given order (422 for another series'
    episode or a repeated one, 409 for an episode that is not completed)."""
    compilation = await export_service.create_compilation(session, series_id, **body.model_dump())
    return await _compilation_read(session, compilation.id)


@compilations_router.patch("/{compilation_id}")
async def update_compilation(
    compilation_id: uuid.UUID, body: CompilationUpdate, session: SessionDep
) -> CompilationChangeRead:
    """Edit the title, episodes, order, or title cards. Anything but the title makes the
    current render draft (409 while it is being rendered)."""
    changes = {
        name: value
        for name, value in body.model_dump(exclude_unset=True).items()
        if value is not None
    }
    _, invalidations = await export_service.update_compilation(session, compilation_id, changes)
    return CompilationChangeRead(
        compilation=await _compilation_read(session, compilation_id),
        invalidations=invalidation_reads(invalidations),
    )


@compilations_router.delete("/{compilation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_compilation(
    compilation_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    """Delete the compilation and its render files (409 while it is being rendered)."""
    await export_service.delete_compilation(session, compilation_id, storage=storage)


@compilations_router.post("/{compilation_id}/render", status_code=status.HTTP_202_ACCEPTED)
async def render_compilation(compilation_id: uuid.UUID, session: SessionDep) -> JobRead:
    """Queue a render of the compilation (409 unless every episode is completed)."""
    job = await export_service.queue_compilation_render(session, compilation_id)
    return JobRead.model_validate(job)


@compilations_router.post("/{compilation_id}/render/approve")
async def approve_compilation_render(
    compilation_id: uuid.UUID, session: SessionDep
) -> CompilationRead:
    await export_service.approve_compilation_render(session, compilation_id)
    return await _compilation_read(session, compilation_id)
