import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import FileResponse, Response

from app.api.deps import (
    EstimatorDep,
    MemberDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    TtsProvidersDep,
    VoiceDesignUnavailableDep,
)
from app.db.enums import CharacterView
from app.db.models.voice_suggestion import VoiceSuggestion
from app.schemas.asset import CharacterDesignAssetList, CharacterDesignAssetRead
from app.schemas.character import (
    CharacterChangeRead,
    CharacterJobsRead,
    CharacterRead,
    CharacterUpdate,
    LibraryUpdateRequest,
    PhotoAsMainRequest,
    SaveToLibraryRequest,
    VoicePreviewRequest,
    VoiceSuggestionList,
    VoiceSuggestionRead,
    VoiceSuggestRequest,
)
from app.schemas.job import JobList, JobRead
from app.schemas.library import CharacterUsageRead, NarrationUseRead, SeriesCopyRead
from app.schemas.scene import invalidation_reads
from app.schemas.voice_design import VoiceCandidateList, VoiceCandidateRead, VoiceDesignRequest
from app.services import (
    character_drafting,
    character_photos,
    character_service,
    library_service,
    voice_design_service,
)
from app.services.project_loading import get_character
from app.services.voice_service import TtsProviders

router = APIRouter(prefix="/characters", tags=["characters"])


async def _character_read(
    session: SessionDep, character_id: uuid.UUID, tts_providers: TtsProviders
) -> CharacterRead:
    """Reload after a change so the response shows every server-side effect."""
    scope, character = await get_character(session, character_id)
    return CharacterRead.from_model(character, series=scope.series, tts_providers=tts_providers)


@router.get("/{character_id}")
async def read_character(
    character_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> CharacterRead:
    return await _character_read(session, character_id, tts_providers)


@router.get("/{character_id}/usage")
async def read_character_usage(character_id: uuid.UUID, session: SessionDep) -> CharacterUsageRead:
    """M34: the series copies of a library character and the narration projects that cast
    it."""
    usage = await library_service.character_usage(session, character_id)
    return CharacterUsageRead(
        series_copies=[
            SeriesCopyRead(
                character_id=copy.character_id,
                name=copy.name,
                series_id=copy.series_id,
                series_title=copy.series_title,
            )
            for copy in usage.series_copies
        ],
        narration_projects=[
            NarrationUseRead(project_id=project.id, title=project.title, stage=project.stage)
            for project in usage.narration_projects
        ],
    )


@router.patch("/{character_id}")
async def update_character(
    character_id: uuid.UUID,
    body: CharacterUpdate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> CharacterChangeRead:
    """Edit a series character. `invalidations` lists what became stale in the episodes in
    progress: a new look makes its main design (and turnaround) and its scenes' images
    draft, a new voice or voice style its line audio, a new name the render."""
    changes = {
        name: value
        for name, value in body.model_dump(exclude_unset=True).items()
        if value is not None
    }
    _, _, invalidations = await character_service.update_character(
        session, character_id, changes, tts_providers=tts_providers
    )
    return CharacterChangeRead(
        character=await _character_read(session, character_id, tts_providers),
        invalidations=invalidation_reads(invalidations),
    )


@router.post("/{character_id}/save-to-library", status_code=status.HTTP_201_CREATED)
async def save_to_library(
    character_id: uuid.UUID,
    body: SaveToLibraryRequest,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    tts_providers: TtsProvidersDep,
    user: MemberDep,
    estimator: EstimatorDep,
) -> CharacterRead:
    """M29: copy a series character into the user's library (created when missing), its
    approved views staying approved. 409 without an approved main design or in a full
    library; 422 for a name the library has (send `name`). Returns the library copy."""
    _, copy = await library_service.save_to_library(
        session,
        character_id,
        owner_id=user.id,
        name=body.name,
        narrator_voice=settings.gemini_default_narrator_voice,
        max_characters=settings.library_max_characters,
        tts_providers=tts_providers,
        storage=storage,
        estimator=estimator,
    )
    return await _character_read(session, copy.id, tts_providers)


@router.post("/{character_id}/library/update")
async def update_from_library(
    character_id: uuid.UUID,
    body: LibraryUpdateRequest,
    session: SessionDep,
    storage: StorageDep,
    estimator: EstimatorDep,
    tts_providers: TtsProvidersDep,
) -> CharacterJobsRead:
    """M29: take the library character's current views again (`is_library_changed`): a
    new main design from them (`series_style`, paid) or the views as they are (`library`).
    The usual invalidations of a new design version follow."""
    _, character, jobs = await library_service.update_from_library(
        session, character_id, look=body.look, storage=storage, estimator=estimator
    )
    return CharacterJobsRead(
        character=await _character_read(session, character.id, tts_providers),
        jobs=[JobRead.model_validate(job) for job in jobs],
    )


@router.post("/{character_id}/photos", status_code=status.HTTP_201_CREATED)
async def upload_photos(
    character_id: uuid.UUID,
    files: Annotated[list[UploadFile], File(description="1 to 3 PNG, JPEG, or WEBP photos.")],
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    estimator: EstimatorDep,
    tts_providers: TtsProvidersDep,
    likeness_consent: Annotated[bool, Form()] = False,
) -> CharacterJobsRead:
    """M29: add photos (at most 3 per character). M52: `likeness_consent` must be true (422
    otherwise; nothing is stored). Metadata is removed before storing. A character's first
    photos are described by a queued paid job."""
    data = [await file.read(settings.style_image_max_bytes + 1) for file in files]
    _, character, job = await character_photos.upload_photos(
        session,
        character_id,
        files=data,
        likeness_consent=likeness_consent,
        storage=storage,
        estimator=estimator,
        max_bytes=settings.style_image_max_bytes,
    )
    return CharacterJobsRead(
        character=await _character_read(session, character.id, tts_providers),
        jobs=[JobRead.model_validate(job)] if job is not None else [],
    )


@router.get(
    "/{character_id}/photos/{photo_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}}},
)
async def read_photo(
    character_id: uuid.UUID, photo_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    """M29: a photo of the character (stored without metadata)."""
    path, mime_type = await character_photos.get_photo_path(session, character_id, photo_id)
    return storage.file_response(path, media_type=mime_type)


@router.delete("/{character_id}/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_photo(
    character_id: uuid.UUID, photo_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    """M29: delete a photo and its file (409 while a main design is being made)."""
    await character_photos.delete_photo(session, character_id, photo_id, storage=storage)


@router.post("/{character_id}/photos/describe", status_code=status.HTTP_202_ACCEPTED)
async def describe_photos(
    character_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """M29: "Describe again": queue a paid description from the photos. When it has
    succeeded, `character_draft` holds it; the character changes only where its
    description or personality were still empty and it has no main design."""
    job = await character_photos.queue_description(session, character_id, estimator=estimator)
    return JobRead.model_validate(job)


@router.post("/{character_id}/designs/main/from-photo", status_code=status.HTTP_202_ACCEPTED)
async def main_design_from_photo(
    character_id: uuid.UUID, body: PhotoAsMainRequest, session: SessionDep
) -> JobRead:
    """M29: a new main design made from one photo as it is (free): upright, fitted inside
    the series' frame on white."""
    job = await character_photos.queue_photo_as_main(session, character_id, body.photo_id)
    return JobRead.model_validate(job)


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_character(
    character_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    """409 while the character is in any episode's cast (archive it instead)."""
    await character_service.delete_character(session, character_id, storage=storage)


@router.post("/{character_id}/archive")
async def archive_character(
    character_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> CharacterRead:
    """Archive a character: it stays in the episodes that cast it but cannot join a cast
    until it is unarchived. Nothing is invalidated."""
    await character_service.set_archived(session, character_id, is_archived=True)
    return await _character_read(session, character_id, tts_providers)


@router.post("/{character_id}/unarchive")
async def unarchive_character(
    character_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> CharacterRead:
    await character_service.set_archived(session, character_id, is_archived=False)
    return await _character_read(session, character_id, tts_providers)


@router.post("/{character_id}/designs/{view}/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_design(
    character_id: uuid.UUID, view: CharacterView, session: SessionDep, estimator: EstimatorDep
) -> JobRead:
    """Queue a new version of one design view (also the first one). A turnaround view
    needs an approved main design (409)."""
    scope, character = await get_character(session, character_id, for_update=True)
    job = await character_service.queue_design(session, scope, character, view, estimator=estimator)
    return JobRead.model_validate(job)


@router.post("/{character_id}/turnaround/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_turnaround(
    character_id: uuid.UUID, session: SessionDep, estimator: EstimatorDep
) -> JobList:
    """Queue every turnaround view lacking one (none, `draft`, `failed`), made from the
    approved main design (409 without one)."""
    scope, character = await get_character(session, character_id, for_update=True)
    jobs = await character_service.queue_turnaround(session, scope, character, estimator=estimator)
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])


@router.post("/{character_id}/designs/{view}/approve")
async def approve_design(
    character_id: uuid.UUID,
    view: CharacterView,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
) -> CharacterRead:
    """M34b: approving the main design of a character without a look description queues
    its description from the design (best effort)."""
    await character_service.approve_design(session, character_id, view, estimator=estimator)
    return await _character_read(session, character_id, tts_providers)


@router.get("/{character_id}/designs/{view}")
async def list_designs(
    character_id: uuid.UUID, view: CharacterView, session: SessionDep
) -> CharacterDesignAssetList:
    """Every version of one design view, newest first."""
    designs = await character_service.list_designs(session, character_id, view)
    return CharacterDesignAssetList(
        designs=[CharacterDesignAssetRead.from_model(design) for design in designs]
    )


@router.post("/{character_id}/designs/{view}/{asset_id}/restore")
async def restore_design(
    character_id: uuid.UUID,
    view: CharacterView,
    asset_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> CharacterChangeRead:
    """Make an older, finished version of a view current again; it goes back to review.
    `invalidations` lists what became stale (a main design takes the turnaround with it,
    and the images of the character's scenes in episodes in progress follow)."""
    invalidations = await character_service.restore_design(session, character_id, view, asset_id)
    return CharacterChangeRead(
        character=await _character_read(session, character_id, tts_providers),
        invalidations=invalidation_reads(invalidations),
    )


@router.post("/{character_id}/voice/preview", status_code=status.HTTP_202_ACCEPTED)
async def preview_voice(
    character_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
    body: VoicePreviewRequest | None = None,
) -> JobRead:
    """Queue a sample of the character's current voice and style. When the job has
    succeeded, the sample is at `/characters/{character_id}/voice/previews/{job_id}/file`."""
    scope, character = await get_character(session, character_id, for_update=True)
    job = await character_service.queue_voice_preview(
        session,
        scope.series,
        character,
        text=body.text if body else None,
        tts_providers=tts_providers,
        estimator=estimator,
    )
    return JobRead.model_validate(job)


@router.get(
    "/{character_id}/voice/previews/{job_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def read_voice_preview(
    character_id: uuid.UUID, job_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    relative_path = await character_service.get_voice_preview_path(
        session, storage, character_id, job_id
    )
    return storage.file_response(relative_path, media_type="audio/mpeg")


@router.post("/{character_id}/voice/design", status_code=status.HTTP_202_ACCEPTED)
async def design_voice(
    character_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
    unavailable_reason: VoiceDesignUnavailableDep,
    estimator: EstimatorDep,
    body: VoiceDesignRequest | None = None,
) -> JobRead:
    """Queue a Voice Design: a new candidate voice with a spoken sample. It does not
    change the character's voice until "Use this voice". 409 unless the series speaks with
    Gemini TTS and Voice Design is configured, while a design of the character is queued or
    running, at 3 open candidates, or at the stored-voice limit."""
    scope, character = await get_character(session, character_id, for_update=True)
    job = await voice_design_service.queue_design(
        session,
        scope,
        character,
        prompt=body.prompt if body else None,
        designer_unavailable_reason=unavailable_reason,
        tts_providers=tts_providers,
        limits=voice_design_service.VoiceDesignLimits(
            max_stored_voices=settings.voice_design_max_stored_voices,
            candidate_max_age_days=settings.voice_candidate_max_age_days,
        ),
        estimator=estimator,
    )
    return JobRead.model_validate(job)


@router.get("/{character_id}/voice/candidates")
async def list_voice_candidates(
    character_id: uuid.UUID, session: SessionDep, settings: SettingsDep
) -> VoiceCandidateList:
    """The character's designed voices waiting for "Use this voice" or "Discard"."""
    candidates = await voice_design_service.list_candidates(session, character_id)
    return VoiceCandidateList(
        candidates=[
            VoiceCandidateRead.from_model(
                candidate, max_age_days=settings.voice_candidate_max_age_days
            )
            for candidate in candidates
        ],
        max_open=voice_design_service.MAX_OPEN_CANDIDATES,
    )


@router.get(
    "/{character_id}/voice/candidates/{candidate_id}/sample",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def read_voice_candidate_sample(
    character_id: uuid.UUID, candidate_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    relative_path = await voice_design_service.get_candidate_sample_path(
        session, character_id, candidate_id
    )
    return storage.file_response(relative_path, media_type="audio/mpeg")


@router.post("/{character_id}/voice/candidates/{candidate_id}/use")
async def use_voice_candidate(
    character_id: uuid.UUID,
    candidate_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    storage: StorageDep,
) -> CharacterChangeRead:
    """Make the candidate the character's voice. `invalidations` lists its line audio in
    episodes in progress that went back to draft; its previous designed voice is released
    if nobody else uses it. The open suggestion round is closed (its suggestions discarded,
    its designed candidate released); candidates designed separately stay open."""
    invalidations = await voice_design_service.use_candidate(
        session, character_id, candidate_id, tts_providers=tts_providers, storage=storage
    )
    return CharacterChangeRead(
        character=await _character_read(session, character_id, tts_providers),
        invalidations=invalidation_reads(invalidations),
    )


@router.post(
    "/{character_id}/voice/candidates/{candidate_id}/discard",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_voice_candidate(
    character_id: uuid.UUID, candidate_id: uuid.UUID, session: SessionDep
) -> None:
    """Release the candidate at once; the background sweep deletes it on Google."""
    await voice_design_service.discard_candidate(session, character_id, candidate_id)


def _design_limits(settings: SettingsDep) -> voice_design_service.VoiceDesignLimits:
    return voice_design_service.VoiceDesignLimits(
        max_stored_voices=settings.voice_design_max_stored_voices,
        candidate_max_age_days=settings.voice_candidate_max_age_days,
    )


def _suggestion_read(suggestion: VoiceSuggestion) -> VoiceSuggestionRead:
    return VoiceSuggestionRead(
        id=suggestion.id,
        character_id=suggestion.character_id,
        voice_name=suggestion.voice_name,
        rank=suggestion.rank,
        reason=suggestion.reason,
        sample_text=suggestion.sample_text,
        sample_url=(
            f"/characters/{suggestion.character_id}/voice/suggestions/{suggestion.id}/sample"
        ),
        created_at=suggestion.created_at,
    )


@router.post("/{character_id}/voice/suggest", status_code=status.HTTP_202_ACCEPTED)
async def suggest_voices(
    character_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    tts_providers: TtsProvidersDep,
    unavailable_reason: VoiceDesignUnavailableDep,
    estimator: EstimatorDep,
    body: VoiceSuggestRequest | None = None,
) -> JobRead:
    """Queue voice suggestions: the best prebuilt voices for the character, each speaking
    the same in-character line (listed by `GET .../voice/suggestions` when done). The
    previous open suggestions are discarded. With `include_designed_voice`, a Voice Design
    candidate speaking that line is queued too. 409 while Gemini TTS is unavailable, while
    suggestions are being made, or when a candidate cannot be designed now."""
    scope, character = await get_character(session, character_id, for_update=True)
    job = await character_drafting.queue_suggestions(
        session,
        scope,
        character,
        include_designed_voice=body.include_designed_voice if body else False,
        tts_providers=tts_providers,
        designer_unavailable_reason=unavailable_reason,
        design_limits=_design_limits(settings),
        storage=storage,
        estimator=estimator,
        count=settings.voice_suggestion_count,
    )
    return JobRead.model_validate(job)


@router.get("/{character_id}/voice/suggestions")
async def list_voice_suggestions(
    character_id: uuid.UUID, session: SessionDep
) -> VoiceSuggestionList:
    """The character's open voice suggestions, best first."""
    suggestions = await character_drafting.list_suggestions(session, character_id)
    return VoiceSuggestionList(suggestions=[_suggestion_read(item) for item in suggestions])


@router.get(
    "/{character_id}/voice/suggestions/{suggestion_id}/sample",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def read_voice_suggestion_sample(
    character_id: uuid.UUID, suggestion_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    relative_path = await character_drafting.get_suggestion_sample_path(
        session, character_id, suggestion_id
    )
    return storage.file_response(relative_path, media_type="audio/mpeg")


@router.post("/{character_id}/voice/suggestions/{suggestion_id}/use")
async def use_voice_suggestion(
    character_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    storage: StorageDep,
) -> CharacterChangeRead:
    """Make the suggested voice the character's voice. `invalidations` lists its line audio
    in episodes in progress that went back to draft. The round's other suggestions are
    discarded and the candidate it asked Voice Design for is released; candidates designed
    separately stay open."""
    invalidations = await character_drafting.use_suggestion(
        session, character_id, suggestion_id, tts_providers=tts_providers, storage=storage
    )
    return CharacterChangeRead(
        character=await _character_read(session, character_id, tts_providers),
        invalidations=invalidation_reads(invalidations),
    )
