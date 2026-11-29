"""Characters from the user's own pictures (M29, `plans/milestones/M29/M29-decisions.md`).

Photos (1 to 3 per character) are uploaded only with the user's confirmation that every
person in them agreed to the use of their likeness (M52 `likeness_consent`, else 422; its
time stored on each photo), and stored only after their metadata was stripped in the request
(`media/image_metadata.py`). A paid
`describe_character_photos` job lets the text model describe the character from them; the
main design is drawn from them (stylized, `character_service.load_design_references`) or
made from one of them as it is (a free `import_character_photo` job).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CharacterSource, CharacterView, ContentStatus, JobType
from app.db.models.character import Character
from app.db.models.character_photo import CharacterPhoto
from app.db.models.job import Job
from app.db.models.series import Series
from app.errors import (
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
    PayloadTooLargeError,
)
from app.legal.terms import require_likeness_consent
from app.media.image_metadata import strip_metadata
from app.providers.base import CastMember, CharacterDraft, TextProvider
from app.services import character_service, storage_usage
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.photo_images import upright_photo
from app.services.project_loading import get_character, get_series_scope
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import SeriesScope, check_character_design_can_change
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, character_photo_path, detect_image_mime_type

MAX_PHOTOS_PER_CHARACTER = 3
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
# The size of a main design made from a photo as it is, per aspect ratio.
_AS_IS_FRAMES = {"16:9": (1920, 1080), "9:16": (1080, 1920)}


@dataclass(frozen=True)
class CleanPhoto:
    data: bytes
    mime_type: str
    orientation: int
    likeness_consent_at: datetime


def clean_photos(
    files: Sequence[bytes], *, likeness_consent: bool, max_bytes: int = DEFAULT_MAX_BYTES
) -> list[CleanPhoto]:
    """Check the consent and every file, and strip their metadata, before anything is
    stored: 422 without the consent, for no file, more than 3, or a file that is not a
    readable PNG, JPEG, or WEBP; 413 over `max_bytes`."""
    consent_at = require_likeness_consent(likeness_consent)
    if not 1 <= len(files) <= MAX_PHOTOS_PER_CHARACTER:
        raise InvalidInputError(
            f"Upload 1 to {MAX_PHOTOS_PER_CHARACTER} photos.", {"count": len(files)}
        )
    cleaned = []
    for data in files:
        if len(data) > max_bytes:
            raise PayloadTooLargeError(
                f"A photo is at most {max_bytes // (1024 * 1024)} MB.",
                {"max_bytes": max_bytes, "bytes": len(data)},
            )
        mime_type = detect_image_mime_type(data)
        if mime_type is None:
            raise InvalidInputError("A photo must be a PNG, JPEG, or WEBP file.")
        clean = strip_metadata(data, mime_type)
        cleaned.append(CleanPhoto(clean.data, mime_type, clean.orientation, consent_at))
    return cleaned


async def _store(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    photos: Sequence[CleanPhoto],
    storage: LocalStorage,
) -> list[str]:
    """Add the cleaned photos to the character (locked); returns the written paths."""
    if len(character.photos) + len(photos) > MAX_PHOTOS_PER_CHARACTER:
        raise InvalidTransitionError(
            f"A character has at most {MAX_PHOTOS_PER_CHARACTER} photos; delete one first.",
            {"character_id": str(character.id)},
        )
    written: list[str] = []
    for photo in photos:
        photo_id = uuid.uuid4()
        path = character_photo_path(scope.series.id, character.id, photo_id, photo.mime_type)
        await storage.write_bytes(path, photo.data)
        written.append(path)
        character.photos.append(
            CharacterPhoto(
                id=photo_id,
                position=len(character.photos),
                file_path=path,
                mime_type=photo.mime_type,
                orientation=photo.orientation,
                likeness_consent_at=photo.likeness_consent_at,
            )
        )
    character.source = CharacterSource.photo
    character.photo_rights_confirmed_at = max(photo.likeness_consent_at for photo in photos)
    return written


async def _has_active_description(session: AsyncSession, character_id: uuid.UUID) -> bool:
    statement = select(
        exists().where(
            Job.job_type == JobType.describe_character_photos,
            Job.target_id == character_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    return bool(await session.scalar(statement))


def _describe_job(session: AsyncSession, series: Series, character: Character) -> Job:
    return create_job(
        session,
        series,
        JobType.describe_character_photos,
        target_id=character.id,
        payload={"character_id": str(character.id), "photo_count": len(character.photos)},
    )


async def _reserve_space(
    session: AsyncSession, storage: LocalStorage, scope: SeriesScope, photos: list[Any]
) -> None:
    """M38: the photos' size against the owner's storage quota."""
    size = sum(len(photo.data) for photo in photos)
    await storage_usage.reserve_upload(session, storage, scope.series.owner_id, size)


async def create_from_photos(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    name: str,
    files: Sequence[bytes],
    likeness_consent: bool,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
    library_max_characters: int,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[SeriesScope, Character, Job]:
    """A new character from 1 to 3 photos, described by a queued job; commits."""
    photos = clean_photos(files, likeness_consent=likeness_consent, max_bytes=max_bytes)
    scope = await get_series_scope(session, series_id, for_update=True)
    voice = await character_service.default_voice(scope.series, tts_providers)
    character = character_service.new_character(
        scope.series,
        name=name,
        personality="",
        visual_description="",
        voice_name=voice,
        voice_style="",
        source=CharacterSource.photo,
        max_characters=library_max_characters,
    )
    await session.flush()
    written = await _store(session, scope, character, photos, storage)
    try:
        await _reserve_space(session, storage, scope, photos)
        job = _describe_job(session, scope.series, character)
        await reserve(session, scope.series, [job], estimator)
        await session.commit()
    except BaseException:
        for path in written:
            await storage.remove_file(path)
        raise
    return scope, character, job


async def upload_photos(
    session: AsyncSession,
    character_id: uuid.UUID,
    *,
    files: Sequence[bytes],
    likeness_consent: bool,
    storage: LocalStorage,
    estimator: CostEstimator = FREE,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[SeriesScope, Character, Job | None]:
    """Add photos to a character; commits. The first ones are described by a queued job
    (later ones: "Describe again")."""
    photos = clean_photos(files, likeness_consent=likeness_consent, max_bytes=max_bytes)
    scope, character = await get_character(session, character_id, for_update=True)
    had_photos = bool(character.photos)
    written = await _store(session, scope, character, photos, storage)
    try:
        await _reserve_space(session, storage, scope, photos)
        job = None
        if not had_photos and not await _has_active_description(session, character.id):
            job = _describe_job(session, scope.series, character)
            await reserve(session, scope.series, [job], estimator)
        await session.commit()
    except BaseException:
        for path in written:
            await storage.remove_file(path)
        raise
    return scope, character, job


def _photo(character: Character, photo_id: uuid.UUID) -> CharacterPhoto:
    photo = next((item for item in character.photos if item.id == photo_id), None)
    if photo is None:
        raise NotFoundError(
            "Photo not found for this character.",
            {"character_id": str(character.id), "photo_id": str(photo_id)},
        )
    return photo


async def get_photo_path(
    session: AsyncSession, character_id: uuid.UUID, photo_id: uuid.UUID
) -> tuple[str, str]:
    """The stored (cleaned) photo's path and mime type; 404 for another user's."""
    _, character = await get_character(session, character_id)
    photo = _photo(character, photo_id)
    return photo.file_path, photo.mime_type


def _is_main_generating(character: Character) -> bool:
    main = character.current_design(CharacterView.main)
    return main is not None and main.status is ContentStatus.generating


async def delete_photo(
    session: AsyncSession, character_id: uuid.UUID, photo_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete a photo and its file; 409 while a main design (which sends the photos) is
    being made."""
    _, character = await get_character(session, character_id, for_update=True)
    photo = _photo(character, photo_id)
    if _is_main_generating(character):
        raise InvalidTransitionError(
            "The main design is being made from the photos; wait until it finishes.",
            {"character_id": str(character_id)},
        )
    character.photos.remove(photo)
    for position, item in enumerate(character.photos):
        item.position = position
    if not character.photos:
        character.source = CharacterSource.described
    await session.commit()
    await storage.remove_file(photo.file_path)


async def queue_description(
    session: AsyncSession, character_id: uuid.UUID, *, estimator: CostEstimator = FREE
) -> Job:
    """ "Describe again": 409 without photos or while a description is being written."""
    scope, character = await get_character(session, character_id, for_update=True)
    if not character.photos:
        raise InvalidTransitionError(
            "Upload a photo of the character first.", {"character_id": str(character_id)}
        )
    if await _has_active_description(session, character.id):
        raise InvalidTransitionError(
            "The photos are being described; wait until it finishes.",
            {"character_id": str(character_id)},
        )
    job = _describe_job(session, scope.series, character)
    await reserve(session, scope.series, [job], estimator)
    await session.commit()
    return job


async def describe(
    session: AsyncSession, job: Job, *, text_provider: TextProvider, storage: LocalStorage
) -> CharacterDraft | None:
    """The `describe_character_photos` job: a draft from the photos (its result). The
    description and personality are written into the character only where they are still
    empty and no main design exists, so the job never invalidates anything by itself. Does
    nothing when the character or its photos are gone."""
    character_id = job.target_id
    if character_id is None:
        return None
    scope, character = await get_character(session, character_id)
    if not character.photos:
        return None
    photos = [await upright_photo(photo, storage) for photo in character.photos]
    existing = [
        CastMember(
            name=other.name,
            personality=other.personality,
            visual_description=other.visual_description,
        )
        for other in scope.series.characters
        if other.id != character.id
    ]
    name, language = character.name, scope.series.language
    style = character_service.design_style(scope.series, character)
    await session.commit()

    draft = await text_provider.describe_character_photos(
        name=name, photos=photos, language=language, style_prompt=style, existing=existing
    )

    _, character = await get_character(session, character_id, for_update=True)
    if character.current_design(CharacterView.main) is None:
        if not character.visual_description.strip():
            character.visual_description = draft.visual_description
        if not character.personality.strip():
            character.personality = draft.personality
        if not character.voice_style.strip():
            character.voice_style = draft.voice_style
    return draft


async def queue_photo_as_main(
    session: AsyncSession, character_id: uuid.UUID, photo_id: uuid.UUID
) -> Job:
    """A new main design made from one photo as it is (free); commits. The usual rules of
    a new main version apply (its turnaround and the scenes it is in go back to draft)."""
    scope, character = await get_character(session, character_id, for_update=True)
    photo = _photo(character, photo_id)
    check_character_design_can_change(scope, character, CharacterView.main)
    asset = await character_service.start_photo_design_version(
        session, scope, character, photo_id=photo.id
    )
    job = create_job(
        session,
        scope.series,
        JobType.import_character_photo,
        target_id=asset.id,
        payload={
            "character_id": str(character.id),
            "photo_id": str(photo.id),
            "view": CharacterView.main.value,
            "version": asset.version,
        },
    )
    await session.commit()
    return job


def as_is_frame(aspect_ratio: str) -> tuple[int, int]:
    return _AS_IS_FRAMES.get(aspect_ratio, _AS_IS_FRAMES["16:9"])


async def produce_photo_design(
    character: Character, photo_id: uuid.UUID, aspect_ratio: str, storage: LocalStorage
) -> tuple[bytes, list[dict[str, str]]]:
    """The photo upright, fitted inside the series' frame on white; fails for good when the
    photo is gone."""
    photo = next((item for item in character.photos if item.id == photo_id), None)
    if photo is None:
        raise InvalidTransitionError(
            "The photo was deleted; upload it again.", {"photo_id": str(photo_id)}
        )
    image = await upright_photo(photo, storage, frame=as_is_frame(aspect_ratio))
    return image.data, [{"type": "character_photo", "id": str(photo.id)}]
