"""Series: standards, style reference images, and change propagation to episodes (§5).

Each change locks the series and its episodes in progress (`get_series_scope`) and
commits. Completed episodes are frozen: a series change never touches them.
"""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    AmbientMode,
    MouthMotion,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)
from app.db.models.asset import CharacterDesignAsset
from app.db.models.character import Character
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series, SeriesStyleImage
from app.errors import (
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
    PayloadTooLargeError,
)
from app.media.pronunciation import changed_words, contains_any
from app.services import storage_usage, voice_suggestions
from app.services.character_service import narration_casts_of
from app.services.designed_voices import release_candidates, sync_designed_voices
from app.services.job_service import has_active_job_in_series
from app.services.music_service import SERIES_MUSIC_FIELDS, apply_series_music
from app.services.ownership import only_visible
from app.services.project_loading import get_series, get_series_scope
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    SeriesScope,
    SpeechAsset,
    apply_series_voice_change,
    lines_of_character,
)
from app.services.tts_provider_change import change_series_provider, check_can_choose
from app.services.voice_service import TtsProviders
from app.storage.local import (
    LocalStorage,
    detect_image_mime_type,
    project_dir_path,
    series_dir_path,
    style_image_path,
)

# Fixed once a character design version or an episode scene exists (they were made in it).
LOCKED_FIELDS = frozenset({"language", "aspect_ratio"})
VOICE_FIELDS = frozenset({"tts_provider", "voice_name"})
# Changing any of these makes the narrator's speech stale in episodes in progress.
NARRATOR_FIELDS = VOICE_FIELDS | {"narration_style", "speech_pace"}
UPDATABLE_FIELDS = (
    LOCKED_FIELDS
    | NARRATOR_FIELDS
    | {
        "title",
        "world_description",
        "tone",
        "target_audience",
        "style_prompt",
        "target_episode_duration_seconds",
        "is_subtitles_enabled",
        # Apply to clips started afterwards; nothing is invalidated.
        "video_resolution",
        "mouth_motion",
        # Applies to renders started afterwards; nothing is invalidated.
        "ambient_mode",
        # M33: applies to generations started afterwards; nothing is invalidated.
        "quality_mode",
        "image_candidates",
        # M36: line audio of episodes in progress whose text contains a changed entry.
        "pronunciations",
        "spending_limit_usd",
        # M36: applies to approvals afterwards; nothing is invalidated.
        "auto_start_clips",
    }
    # The default music: the renders of the episodes in progress that play it go to draft.
    | SERIES_MUSIC_FIELDS
)
DEFAULT_MAX_STYLE_IMAGES = 3
DEFAULT_STYLE_IMAGE_MAX_BYTES = 10 * 1024 * 1024


async def list_series(session: AsyncSession) -> Sequence[Series]:
    # M29: the character library is a series of its own, never listed with the shows.
    statement = only_visible(
        select(Series).where(Series.is_library.is_(False)).order_by(Series.created_at.desc()),
        Series.owner_id,
    )
    return (await session.scalars(statement)).all()


async def list_episodes(session: AsyncSession, series_id: uuid.UUID) -> Sequence[Project]:
    """The series' episodes, oldest first."""
    await get_series(session, series_id)
    statement = select(Project).where(Project.series_id == series_id).order_by(Project.created_at)
    return (await session.scalars(statement)).all()


async def create_series(
    session: AsyncSession,
    *,
    title: str,
    world_description: str,
    tone: str,
    target_audience: str,
    language: str,
    aspect_ratio: str,
    style_prompt: str,
    tts_provider: TtsProviderName | None,
    voice_name: str,
    narration_style: str,
    target_episode_duration_seconds: int,
    is_subtitles_enabled: bool,
    tts_providers: TtsProviders,
    speech_pace: SpeechPace = SpeechPace.normal,
    video_resolution: VideoResolution = VideoResolution.p720,
    mouth_motion: MouthMotion = MouthMotion.closed,
    spending_limit_usd: Decimal | None = None,
    ambient_mode: AmbientMode = AmbientMode.keep,
    quality_mode: QualityMode = QualityMode.off,
    image_candidates: int = 1,
    owner_id: uuid.UUID,
) -> Series:
    """`tts_provider` None means the default (TTS_PROVIDER); 422 unless the provider is
    available and `voice_name` (the narrator) is one of its voices."""
    provider_name = tts_provider or tts_providers.default
    check_can_choose(provider_name)
    tts_providers.check_voice(provider_name, voice_name)
    series = Series(
        owner_id=owner_id,
        title=title,
        world_description=world_description,
        tone=tone,
        target_audience=target_audience,
        language=language,
        aspect_ratio=aspect_ratio,
        style_prompt=style_prompt,
        tts_provider=provider_name,
        voice_name=voice_name,
        narration_style=narration_style,
        speech_pace=speech_pace,
        target_episode_duration_seconds=target_episode_duration_seconds,
        is_subtitles_enabled=is_subtitles_enabled,
        video_resolution=video_resolution,
        mouth_motion=mouth_motion,
        ambient_mode=ambient_mode,
        quality_mode=quality_mode,
        image_candidates=image_candidates,
        spending_limit_usd=spending_limit_usd,
        characters=[],
        style_images=[],
        music_tracks=[],
    )
    session.add(series)
    await session.commit()
    return series


async def update_series(
    session: AsyncSession,
    series_id: uuid.UUID,
    changes: dict[str, Any],
    *,
    tts_providers: TtsProviders,
    storage: LocalStorage | None = None,
) -> tuple[Series, list[Invalidation]]:
    """Change the series' standards; returns what changed in the episodes in progress.

    Everything but the narrator's voice applies to generations started afterwards.
    `language` and `aspect_ratio` are 409 once a character design version or an episode
    scene exists. `voice_name` is validated against the provider (422). A new narrator
    voice or narration style makes the narrator lines' audio draft; 409 while that audio or
    a render is generating. M28: a new `tts_provider` gives the narrator (unless the
    request names one of its voices) and every character a voice of it, recorded as
    visible replacements (`tts_provider_changed`).
    """
    unknown = set(changes) - UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"Not updatable: {sorted(unknown)}")
    scope = await get_series_scope(session, series_id, for_update=True)
    series = scope.series
    changed = {name: value for name, value in changes.items() if getattr(series, name) != value}
    locked = sorted(set(changed) & LOCKED_FIELDS)
    if locked and await _has_made_content(session, series):
        raise InvalidTransitionError(
            f"Cannot change {', '.join(locked)} after character designs or episode scenes exist.",
            details={"fields": locked},
        )
    invalidations: list[Invalidation] = []
    discarded_samples: list[str] = []
    if "tts_provider" in changed:
        # M28: everyone gets a voice of the new provider (visible replacements).
        changed.pop("voice_name", None)
        invalidations, discarded_samples = await change_series_provider(
            session,
            scope,
            changed.pop("tts_provider"),
            narrator_voice=changes.get("voice_name"),
            tts_providers=tts_providers,
        )
    elif set(changed) & VOICE_FIELDS:
        tts_providers.check_voice(series.tts_provider, changed.get("voice_name", series.voice_name))
    if set(changed) & NARRATOR_FIELDS:
        invalidations += apply_series_voice_change(scope, narrator_speech(scope))
    if "pronunciations" in changed:
        invalidations += apply_series_voice_change(
            scope,
            speech_with_words(
                scope, changed_words(series.pronunciations or [], changed["pronunciations"])
            ),
            InvalidationReason.pronunciation_changed,
        )
    music = {name: changed.pop(name) for name in list(changed) if name in SERIES_MUSIC_FIELDS}
    if music:
        invalidations += apply_series_music(scope, music)
    for name, value in changed.items():
        setattr(series, name, value)
    # A new narrator voice can leave a designed voice unused.
    await sync_designed_voices(session)
    await session.commit()
    if storage is not None:
        await voice_suggestions.remove_samples(storage, discarded_samples)
    return series, invalidations


async def _has_made_content(session: AsyncSession, series: Series) -> bool:
    """Whether any character design version or episode scene exists."""
    has_design = await session.scalar(
        select(
            exists().where(
                CharacterDesignAsset.character_id == Character.id,
                Character.series_id == series.id,
            )
        )
    )
    has_scene = await session.scalar(
        select(exists().where(Scene.project_id == Project.id, Project.series_id == series.id))
    )
    return bool(has_design or has_scene)


def narrator_speech(scope: SeriesScope) -> dict[uuid.UUID, Sequence[SpeechAsset | None]]:
    """Per episode in progress: the current audio of the narrator's lines."""
    return {
        episode.id: [line.current_audio for line in lines_of_character(episode, None)]
        for episode in scope.episodes
    }


def speech_with_words(
    scope: SeriesScope, words: set[str]
) -> dict[uuid.UUID, Sequence[SpeechAsset | None]]:
    """M36, per episode in progress: the current audio of the lines that say one of
    `words`."""
    return {
        episode.id: [
            line.current_audio
            for scene in episode.scenes
            for line in scene.lines
            if contains_any(line.text, words)
        ]
        for episode in scope.episodes
    }


async def delete_series(
    session: AsyncSession, series_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete the series, its episodes, characters, and files; 409 while any job of the
    series or of one of its episodes is queued or running."""
    series = await get_series(session, series_id, for_update=True)
    # M34: a library's characters may be in narration casts (RESTRICT).
    in_narration = await narration_casts_of(
        session, [character.id for character in series.characters]
    )
    if in_narration:
        raise InvalidTransitionError(
            "Characters of this library are in the cast of a narration project; remove "
            "them there first.",
            details={"project_ids": [str(project_id) for project_id in in_narration]},
        )
    if await has_active_job_in_series(session, series.id):
        raise InvalidTransitionError(
            "The series has jobs in progress; wait until they finish to delete it.",
            details={"series_id": str(series.id)},
        )
    episode_ids = list(
        await session.scalars(select(Project.id).where(Project.series_id == series.id))
    )
    # Episodes first: their casts and lines refer to the characters (RESTRICT).
    await session.execute(delete(Project).where(Project.series_id == series.id))
    await release_candidates(session, series_id=series.id)
    await session.delete(series)
    await sync_designed_voices(session)
    await session.commit()
    for episode_id in episode_ids:
        await storage.remove_dir(project_dir_path(episode_id))
    await storage.remove_dir(series_dir_path(series_id))


# --- Style reference images ---------------------------------------------------------------


async def add_style_image(
    session: AsyncSession,
    series_id: uuid.UUID,
    data: bytes,
    *,
    storage: LocalStorage,
    max_images: int = DEFAULT_MAX_STYLE_IMAGES,
    max_bytes: int = DEFAULT_STYLE_IMAGE_MAX_BYTES,
) -> SeriesStyleImage:
    """Store an uploaded style reference image (last); applies to generations started
    afterwards, nothing is invalidated.

    The type is detected from the content (PNG, JPEG, WEBP), never from a name: 422
    otherwise (also for an empty file); 413 over `max_bytes`; 409 at `max_images`.
    """
    if len(data) > max_bytes:
        raise PayloadTooLargeError(
            f"A style image is at most {max_bytes // (1024 * 1024)} MB.",
            {"max_bytes": max_bytes, "bytes": len(data)},
        )
    mime_type = detect_image_mime_type(data)
    if mime_type is None:
        raise InvalidInputError(
            "A style image must be a PNG, JPEG, or WEBP file.", {"bytes": len(data)}
        )
    series = await get_series(session, series_id, for_update=True)
    if len(series.style_images) >= max_images:
        raise InvalidTransitionError(
            f"A series has at most {max_images} style images.", {"series_id": str(series.id)}
        )
    image_id = uuid.uuid4()
    relative_path = style_image_path(series.id, image_id, mime_type)
    await storage.write_bytes(relative_path, data)
    try:
        await storage_usage.reserve_upload(session, storage, series.owner_id, len(data))
        image = SeriesStyleImage(
            id=image_id,
            position=len(series.style_images),
            file_path=relative_path,
            mime_type=mime_type,
        )
        series.style_images.append(image)
        await session.commit()
    except BaseException:
        await storage.remove_file(relative_path)
        raise
    return image


async def delete_style_image(
    session: AsyncSession, series_id: uuid.UUID, image_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    series = await get_series(session, series_id, for_update=True)
    image = next((item for item in series.style_images if item.id == image_id), None)
    if image is None:
        raise NotFoundError(
            "Style image not found.", {"series_id": str(series_id), "image_id": str(image_id)}
        )
    series.style_images.remove(image)
    for position, other in enumerate(series.style_images):
        other.position = position
    await session.commit()
    await storage.remove_file(image.file_path)


async def get_style_image(
    session: AsyncSession, series_id: uuid.UUID, image_id: uuid.UUID
) -> SeriesStyleImage:
    series = await get_series(session, series_id)
    image = next((item for item in series.style_images if item.id == image_id), None)
    if image is None:
        raise NotFoundError(
            "Style image not found.", {"series_id": str(series_id), "image_id": str(image_id)}
        )
    return image
