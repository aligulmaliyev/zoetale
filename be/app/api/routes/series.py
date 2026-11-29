import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse, Response

from app.api.deps import (
    EstimatorDep,
    MemberDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    TtsProvidersDep,
)
from app.db.models.job import Job
from app.schemas.character import (
    CharacterCreate,
    CharacterDraftRequest,
    CharacterJobsRead,
    CharacterRead,
    FromLibraryRequest,
)
from app.schemas.job import JobList, JobRead
from app.schemas.project import EpisodeCreate, ProjectList, ProjectRead, ProjectSummary
from app.schemas.scene import invalidation_reads
from app.schemas.series import (
    SeriesChangeRead,
    SeriesCreate,
    SeriesList,
    SeriesRead,
    SeriesSummary,
    SeriesUpdate,
    StyleImageRead,
)
from app.services import (
    character_drafting,
    character_photos,
    character_service,
    episode_service,
    job_service,
    library_service,
    series_service,
)
from app.services.music_service import TRACK_FIELDS
from app.services.project_loading import get_character, get_project, get_series
from app.services.voice_service import TtsProviders

router = APIRouter(prefix="/series", tags=["series"])


def _money(value: float | None) -> Decimal | None:
    return Decimal(str(value)).quantize(Decimal("0.0001")) if value is not None else None


async def _series_read(
    session: SessionDep, series_id: uuid.UUID, tts_providers: TtsProviders
) -> SeriesRead:
    """Reload after a change so the response shows every server-side effect."""
    return SeriesRead.from_model(await get_series(session, series_id), tts_providers=tts_providers)


@router.get("")
async def list_series(session: SessionDep) -> SeriesList:
    series = await series_service.list_series(session)
    return SeriesList(series=[SeriesSummary.from_model(item) for item in series])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_series(
    body: SeriesCreate,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
    user: MemberDep,
) -> SeriesRead:
    """The standards every episode inherits. `tts_provider` and `voice_name` (the
    narrator) are validated together (422)."""
    values = body.model_dump()
    values["video_resolution"] = body.video_resolution or settings.default_video_resolution
    values["spending_limit_usd"] = _money(body.spending_limit_usd)
    series = await series_service.create_series(
        session, **values, tts_providers=tts_providers, owner_id=user.id
    )
    return await _series_read(session, series.id, tts_providers)


@router.get("/{series_id}")
async def read_series(
    series_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> SeriesRead:
    return await _series_read(session, series_id, tts_providers)


@router.patch("/{series_id}")
async def update_series(
    series_id: uuid.UUID,
    body: SeriesUpdate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    storage: StorageDep,
) -> SeriesChangeRead:
    """Change the standards. `invalidations` lists what changed in episodes in progress.
    A new `tts_provider` (M28) gives the narrator (unless `voice_name` is one of its voices)
    and every character a voice of it, each shown as a voice replacement; 403
    `engine_not_allowed` for ElevenLabs when your role may not use platform engines."""
    changes = {
        name: value
        for name, value in body.model_dump(exclude_unset=True).items()
        # An explicit null removes the limit, or clears a default music track.
        if value is not None or name == "spending_limit_usd" or name in TRACK_FIELDS
    }
    if "spending_limit_usd" in changes:
        changes["spending_limit_usd"] = _money(body.spending_limit_usd)
    _, invalidations = await series_service.update_series(
        session, series_id, changes, tts_providers=tts_providers, storage=storage
    )
    series = await _series_read(session, series_id, tts_providers)
    return SeriesChangeRead(**series.model_dump(), invalidations=invalidation_reads(invalidations))


@router.delete("/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_series(series_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    """Delete the series, its episodes, characters, and files (409 while a job runs)."""
    await series_service.delete_series(session, series_id, storage=storage)


@router.post("/{series_id}/style-images", status_code=status.HTTP_201_CREATED)
async def upload_style_image(
    series_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="PNG, JPEG, or WEBP; at most 10 MB.")],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> StyleImageRead:
    """Upload a style reference image. The type is detected from the content (never the
    file name or declared type): 422 otherwise, 413 when too large, 409 when the series
    already has the maximum."""
    data = await file.read(settings.style_image_max_bytes + 1)
    image = await series_service.add_style_image(
        session,
        series_id,
        data,
        storage=storage,
        max_images=settings.series_max_style_images,
        max_bytes=settings.style_image_max_bytes,
    )
    return StyleImageRead.from_model(image)


@router.delete("/{series_id}/style-images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_style_image(
    series_id: uuid.UUID, image_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    await series_service.delete_style_image(session, series_id, image_id, storage=storage)


@router.get(
    "/{series_id}/style-images/{image_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}}},
)
async def read_style_image(
    series_id: uuid.UUID, image_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    image = await series_service.get_style_image(session, series_id, image_id)
    return storage.file_response(image.file_path, media_type=image.mime_type)


@router.post("/{series_id}/characters", status_code=status.HTTP_201_CREATED)
async def add_character(
    series_id: uuid.UUID,
    body: CharacterCreate,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
) -> CharacterRead:
    """Add a character; generate and approve its main design, then its turnaround. M29: a
    library character may have its own `style_prompt` (422 in a series)."""
    series, character = await character_service.add_character(
        session,
        series_id,
        **body.model_dump(),
        tts_providers=tts_providers,
        library_max_characters=settings.library_max_characters,
    )
    return CharacterRead.from_model(character, series=series, tts_providers=tts_providers)


async def _character_jobs(
    session: SessionDep,
    character_id: uuid.UUID,
    jobs: list[Job],
    tts_providers: TtsProviders,
) -> CharacterJobsRead:
    scope, character = await get_character(session, character_id)
    return CharacterJobsRead(
        character=CharacterRead.from_model(
            character, series=scope.series, tts_providers=tts_providers
        ),
        jobs=[JobRead.model_validate(job) for job in jobs],
    )


@router.post("/{series_id}/characters/from-library", status_code=status.HTTP_201_CREATED)
async def add_character_from_library(
    series_id: uuid.UUID,
    body: FromLibraryRequest,
    session: SessionDep,
    storage: StorageDep,
    estimator: EstimatorDep,
    tts_providers: TtsProvidersDep,
) -> CharacterJobsRead:
    """M29: copy a character of the user's library into the series. `series_style` queues
    a new main design drawn from the library views (paid); `library` copies the approved
    views as they are, waiting for review. 409 without an approved library main design or
    in a full series; 422 for a name the series has (send `name`)."""
    _, character, jobs = await library_service.copy_from_library(
        session,
        series_id,
        library_character_id=body.library_character_id,
        look=body.look,
        name=body.name,
        tts_providers=tts_providers,
        storage=storage,
        estimator=estimator,
    )
    return await _character_jobs(session, character.id, jobs, tts_providers)


@router.post("/{series_id}/characters/from-photos", status_code=status.HTTP_201_CREATED)
async def add_character_from_photos(
    series_id: uuid.UUID,
    name: Annotated[str, Form(min_length=1, max_length=60)],
    files: Annotated[list[UploadFile], File(description="1 to 3 PNG, JPEG, or WEBP photos.")],
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    estimator: EstimatorDep,
    tts_providers: TtsProvidersDep,
    likeness_consent: Annotated[bool, Form()] = False,
) -> CharacterJobsRead:
    """M29: a character from the user's photos. M52: `likeness_consent` must be true: every
    person in them agreed to the use of their likeness (422 otherwise; nothing is stored;
    its time is stored on each photo). Metadata is removed before the files are stored; a
    paid job describes the character from them."""
    data = [await file.read(settings.style_image_max_bytes + 1) for file in files]
    _, character, job = await character_photos.create_from_photos(
        session,
        series_id,
        name=name,
        files=data,
        likeness_consent=likeness_consent,
        tts_providers=tts_providers,
        storage=storage,
        estimator=estimator,
        library_max_characters=settings.library_max_characters,
        max_bytes=settings.style_image_max_bytes,
    )
    return await _character_jobs(session, character.id, [job], tts_providers)


@router.post("/{series_id}/characters/draft", status_code=status.HTTP_202_ACCEPTED)
async def draft_character(
    series_id: uuid.UUID,
    body: CharacterDraftRequest,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
) -> JobRead:
    """Queue a character draft from a name or short phrase in the series language. When the
    job has succeeded, `character_draft` holds name, personality, look, and voice style;
    nothing is created until it is saved with `POST /series/{series_id}/characters`. 409
    when the series already has the maximum of characters."""
    job = await character_drafting.queue_draft(
        session,
        series_id,
        phrase=body.phrase,
        estimator=estimator,
        library_max_characters=settings.library_max_characters,
    )
    return JobRead.model_validate(job)


@router.get("/{series_id}/episodes")
async def list_episodes(series_id: uuid.UUID, session: SessionDep) -> ProjectList:
    episodes = await series_service.list_episodes(session, series_id)
    return ProjectList(projects=[ProjectSummary.from_model(episode) for episode in episodes])


@router.post("/{series_id}/episodes", status_code=status.HTTP_201_CREATED)
async def create_episode(
    series_id: uuid.UUID,
    body: EpisodeCreate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectRead:
    """An episode with a cast of ready characters (409 for one that is not ready)."""
    project = await episode_service.create_episode(
        session, series_id, **body.model_dump(), tts_providers=tts_providers
    )
    return ProjectRead.from_model(
        await get_project(session, project.id), tts_providers=tts_providers
    )


@router.get("/{series_id}/jobs")
async def list_series_jobs(
    series_id: uuid.UUID,
    session: SessionDep,
    status_filter: Annotated[Literal["active"] | None, Query(alias="status")] = None,
) -> JobList:
    """Series-level jobs (character designs, voice previews), newest first; `status=active`
    returns only queued and running ones."""
    await get_series(session, series_id)
    jobs = await job_service.list_series_jobs(
        session, series_id, is_active_only=status_filter == "active"
    )
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])
