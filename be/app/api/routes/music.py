import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import FileResponse, Response

from app.api.deps import (
    EstimatorDep,
    MusicUnavailableDep,
    SessionDep,
    SettingsDep,
    StorageDep,
)
from app.db.enums import MusicRole
from app.db.models.project import Project
from app.errors import InvalidInputError, NotFoundError
from app.providers.factory import music_model_name
from app.schemas.job import JobRead
from app.schemas.music import (
    MusicGenerateRequest,
    MusicGenerationRead,
    MusicLibraryRead,
    MusicTrackRead,
)
from app.services import music_service
from app.services.generation_access import unavailable_code
from app.services.project_loading import get_project, get_series

series_router = APIRouter(prefix="/series", tags=["music"])
projects_router = APIRouter(prefix="/projects", tags=["music"])
tracks_router = APIRouter(prefix="/music-tracks", tags=["music"])


@series_router.get("/{series_id}/music")
async def read_music_library(
    series_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    unavailable_reason: MusicUnavailableDep,
) -> MusicLibraryRead:
    """The series' music tracks, and what generating one costs."""
    series = await get_series(session, series_id)
    return MusicLibraryRead(
        tracks=[MusicTrackRead.from_model(track) for track in series.music_tracks],
        generation=MusicGenerationRead(
            is_available=unavailable_reason is None,
            unavailable_reason=unavailable_reason,
            unavailable_code=unavailable_code(unavailable_reason),
            model=music_model_name(settings),
            price_usd=float(estimator.music()),
        ),
        max_upload_bytes=settings.music_max_bytes,
        intro_max_seconds=settings.music_intro_max_seconds,
    )


@series_router.post("/{series_id}/music/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_music(
    series_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="MP3, WAV, or M4A.")],
    role: Annotated[MusicRole, Form()],
    title: Annotated[str, Form(min_length=1, max_length=200)],
    rights_confirmed: Annotated[
        bool, Form(description="The user holds the rights to use this music (required).")
    ],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> JobRead:
    """Upload a track (the type is detected from the content: 422 otherwise, also without
    the rights confirmation; 413 when too large). A job checks it plays and is not too
    long; the track then waits for approval."""
    data = await file.read(settings.music_max_bytes + 1)
    series = await get_series(session, series_id, for_update=True)
    job = await music_service.upload_track(
        session,
        series,
        data,
        role=role,
        title=title,
        is_rights_confirmed=rights_confirmed,
        storage=storage,
        max_bytes=settings.music_max_bytes,
    )
    return JobRead.model_validate(job)


@series_router.post("/{series_id}/music/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_music(
    series_id: uuid.UUID,
    body: MusicGenerateRequest,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    unavailable_reason: MusicUnavailableDep,
) -> JobRead:
    """Queue an instrumental track (paid with Lyria). 409 `cost_changed` unless
    `expected_cost_usd` is the current price, `budget_exceeded` past the series' limit, or
    when music cannot be generated."""
    series = await get_series(session, series_id, for_update=True)
    job = await music_service.queue_generation(
        session,
        series,
        role=body.role,
        title=body.title,
        prompt=body.prompt,
        expected_cost_usd=Decimal(str(body.expected_cost_usd)),
        estimator=estimator,
        model=music_model_name(settings),
        unavailable_reason=unavailable_reason,
    )
    return JobRead.model_validate(job)


# --- A narration project's own library ----------------------------------------------------------


async def _narration_project(
    session: SessionDep, project_id: uuid.UUID, *, for_update: bool = False
) -> Project:
    """A narration project (422 for an episode: it uses its series' library)."""
    project = await get_project(session, project_id, for_update=for_update)
    if project.is_cartoon:
        raise InvalidInputError(
            "An episode uses its series' music library.", {"project_id": str(project_id)}
        )
    return project


@projects_router.get("/{project_id}/music")
async def read_project_music_library(
    project_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    unavailable_reason: MusicUnavailableDep,
) -> MusicLibraryRead:
    """A narration project's own music tracks, and what generating one costs."""
    project = await _narration_project(session, project_id)
    return MusicLibraryRead(
        tracks=[MusicTrackRead.from_model(track) for track in project.music_tracks],
        generation=MusicGenerationRead(
            is_available=unavailable_reason is None,
            unavailable_reason=unavailable_reason,
            unavailable_code=unavailable_code(unavailable_reason),
            model=music_model_name(settings),
            price_usd=float(estimator.music()),
        ),
        max_upload_bytes=settings.music_max_bytes,
        intro_max_seconds=settings.music_intro_max_seconds,
    )


@projects_router.post("/{project_id}/music/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_project_music(
    project_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="MP3, WAV, or M4A.")],
    role: Annotated[MusicRole, Form()],
    title: Annotated[str, Form(min_length=1, max_length=200)],
    rights_confirmed: Annotated[
        bool, Form(description="The user holds the rights to use this music (required).")
    ],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> JobRead:
    """Upload a track to a narration project's library (as the series upload)."""
    data = await file.read(settings.music_max_bytes + 1)
    project = await _narration_project(session, project_id, for_update=True)
    job = await music_service.upload_track(
        session,
        project,
        data,
        role=role,
        title=title,
        is_rights_confirmed=rights_confirmed,
        storage=storage,
        max_bytes=settings.music_max_bytes,
    )
    return JobRead.model_validate(job)


@projects_router.post("/{project_id}/music/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_project_music(
    project_id: uuid.UUID,
    body: MusicGenerateRequest,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    unavailable_reason: MusicUnavailableDep,
) -> JobRead:
    """Queue an instrumental track for a narration project (paid, as for a series)."""
    project = await _narration_project(session, project_id, for_update=True)
    job = await music_service.queue_generation(
        session,
        project,
        role=body.role,
        title=body.title,
        prompt=body.prompt,
        expected_cost_usd=Decimal(str(body.expected_cost_usd)),
        estimator=estimator,
        model=music_model_name(settings),
        unavailable_reason=unavailable_reason,
    )
    return JobRead.model_validate(job)


@tracks_router.post("/{track_id}/approve")
async def approve_track(track_id: uuid.UUID, session: SessionDep) -> MusicTrackRead:
    return MusicTrackRead.from_model(await music_service.approve_track(session, track_id))


@tracks_router.delete("/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_track(track_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    """Delete a track (409 while it is being made or the series or an episode plays it)."""
    await music_service.delete_track(session, track_id, storage=storage)


@tracks_router.get(
    "/{track_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}, "audio/mp4": {}}}},
)
async def read_track_file(
    track_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    """The track's audio (supports `Range`)."""
    _, track = await music_service.get_track(session, track_id)
    if track.file_path is None:
        raise NotFoundError("The track has no file yet.", {"track_id": str(track_id)})
    if not await storage.exists(track.file_path):
        raise NotFoundError("The track's file is missing.", {"track_id": str(track_id)})
    return storage.file_response(track.file_path, media_type=track.mime_type or "audio/mpeg")
