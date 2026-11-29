import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    AmbientMode,
    MouthMotion,
    ProjectFormat,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)
from app.db.models.project import Project
from app.errors import InvalidInputError, InvalidTransitionError
from app.media.pronunciation import changed_words, contains_any
from app.services.designed_voices import sync_designed_voices
from app.services.export_service import has_active_export_job, invalidate_compilations_of
from app.services.job_service import has_active_job
from app.services.music_service import EPISODE_MUSIC_FIELDS, TRACK_FIELDS, apply_project_music
from app.services.ownership import only_visible
from app.services.project_cast import library_cast_links
from app.services.project_loading import get_project, get_series
from app.services.project_settings import effective_settings
from app.services.recurring_subjects import replace_subjects
from app.services.script_service import check_no_script_job
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    advance_stage,
    apply_voice_change,
)
from app.services.tts_provider_change import change_project_provider, check_can_choose
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, project_dir_path

# Settings that shaped the script; they cannot change once the project has scenes.
LOCKED_AFTER_SCRIPT_FIELDS = frozenset({"language", "aspect_ratio", "target_duration_seconds"})
# The voice ID only means something together with its provider; they are validated together.
VOICE_FIELDS = frozenset({"tts_provider", "voice_name"})
# Changing any of these makes the speech made with the old voice stale (§5).
SPEECH_FIELDS = VOICE_FIELDS | {"narration_style", "speech_pace"}
UPDATABLE_FIELDS = (
    LOCKED_AFTER_SCRIPT_FIELDS
    | VOICE_FIELDS
    | {"title", "topic", "style_prompt", "narration_style", "is_subtitles_enabled"}
    # M37: the narrator's pace; its speech goes to draft like a style change.
    | {"speech_pace"}
    # Apply to clips started afterwards; nothing is invalidated.
    | {"video_resolution", "mouth_motion"}
    # Applies to renders started afterwards; nothing is invalidated.
    | {"ambient_mode"}
    # M33: applies to generations started afterwards; nothing is invalidated.
    | {"quality_mode", "image_candidates"}
    # Release 1.9, narration: applies to images started afterwards; nothing is invalidated.
    | {"allow_kit_text"}
    | EPISODE_MUSIC_FIELDS
    # M33: narration only; their images go to draft when a shown subject changes.
    | {"recurring_subjects"}
    # M36, narration: speech whose text contains a changed entry goes to draft.
    | {"pronunciations"}
)
# An episode inherits everything else from its series (§5); its music is its own (M20).
EPISODE_FIELDS = (
    frozenset({"title", "topic", "target_duration_seconds", "is_subtitles_enabled"})
    | EPISODE_MUSIC_FIELDS
)
# Only episodes override the subtitles default (narration projects choose per render).
# Narration projects pick their music from their own library (`off` or `custom`).
NARRATION_FIELDS = UPDATABLE_FIELDS - {"is_subtitles_enabled"}


def _sent_subjects(project: Project) -> list[dict[str, object]]:
    """The project's subjects as a PATCH would send them unchanged."""
    return [
        {
            "id": uuid.UUID(subject["id"]),
            "name": subject["name"],
            "description": subject["description"],
        }
        for subject in project.recurring_subjects
    ]


async def list_projects(session: AsyncSession) -> Sequence[Project]:
    """Narration projects, newest first (episodes are listed per series)."""
    statement = only_visible(
        select(Project)
        .where(Project.format == ProjectFormat.narration)
        .order_by(Project.created_at.desc()),
        Project.owner_id,
    )
    return (await session.scalars(statement)).all()


async def create_project(
    session: AsyncSession,
    *,
    title: str,
    topic: str,
    language: str,
    voice_name: str,
    tts_provider: TtsProviderName | None,
    narration_style: str,
    aspect_ratio: str,
    target_duration_seconds: int,
    style_prompt: str,
    tts_providers: TtsProviders,
    speech_pace: SpeechPace = SpeechPace.normal,
    video_resolution: VideoResolution = VideoResolution.p720,
    mouth_motion: MouthMotion = MouthMotion.closed,
    ambient_mode: AmbientMode = AmbientMode.drop,
    quality_mode: QualityMode = QualityMode.off,
    image_candidates: int = 1,
    allow_kit_text: bool = False,
    owner_id: uuid.UUID,
    character_ids: Sequence[uuid.UUID] = (),
    commit: bool = True,
) -> Project:
    """A narration project (episodes are created inside a series). `tts_provider` None
    means the default (TTS_PROVIDER); 422 unless the provider is available and
    `voice_name` is one of its voices. M34: `character_ids` are library characters of the
    owner its scenes may show (`project_cast.library_cast_links`: 404, 422, 409)."""
    provider_name = tts_provider or tts_providers.default
    check_can_choose(provider_name)
    tts_providers.check_voice(provider_name, voice_name)
    cast_links = await library_cast_links(
        session, character_ids, owner_id=owner_id, style_prompt=style_prompt
    )
    project = Project(
        owner_id=owner_id,
        title=title,
        topic=topic,
        language=language,
        format=ProjectFormat.narration,
        voice_name=voice_name,
        tts_provider=provider_name,
        narration_style=narration_style,
        speech_pace=speech_pace,
        aspect_ratio=aspect_ratio,
        target_duration_seconds=target_duration_seconds,
        style_prompt=style_prompt,
        video_resolution=video_resolution,
        mouth_motion=mouth_motion,
        ambient_mode=ambient_mode,
        quality_mode=quality_mode,
        image_candidates=image_candidates,
        allow_kit_text=allow_kit_text,
        scenes=[],
        cast_links=[],
        library_cast_links=cast_links,
        render_assets=[],
        current_render=None,
    )
    session.add(project)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return project


async def update_project(
    session: AsyncSession,
    project_id: uuid.UUID,
    changes: dict[str, Any],
    *,
    tts_providers: TtsProviders,
) -> tuple[Project, list[Invalidation]]:
    """Change project settings; returns what became stale.

    Narration: `title`, `topic`, `tts_provider`, `voice_name`, `narration_style`, and
    `style_prompt` can always change and apply to generations started afterwards.
    `tts_provider` and `voice_name` are checked together: 422 unless the provider is
    available and the voice is one of its voices. A voice change makes the scene audio
    draft (409 while it or the render is generating). `language`, `aspect_ratio`, and
    `target_duration_seconds` shaped the script, so changing them once scenes exist is 409.

    Episode: only `title`, `topic`, `target_duration_seconds` (409 once it has scenes),
    `is_subtitles_enabled` (None: the series default), and its music (`music_mode`, its
    own track picks; the render goes to draft); inherited standards are 422 here and
    change on the series.
    """
    unknown = set(changes) - UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"Not updatable: {sorted(unknown)}")
    series_id = await session.scalar(select(Project.series_id).where(Project.id == project_id))
    if series_id is not None and set(changes) & EPISODE_MUSIC_FIELDS:
        # Lock order: the series (its music library) before the episode.
        await get_series(session, series_id, for_update=True)
    project = await get_project(session, project_id, for_update=True)
    subjects = changes.pop("recurring_subjects", None)
    pronunciations = changes.pop("pronunciations", None)
    if project.is_cartoon and "allow_kit_text" in changes:
        raise InvalidInputError(
            "Numbers and names on clothing are a narration project setting.",
            {"fields": ["allow_kit_text"]},
        )
    allowed = EPISODE_FIELDS if project.is_cartoon else NARRATION_FIELDS
    not_allowed = sorted(set(changes) - allowed)
    if not_allowed:
        raise InvalidInputError(
            (
                f"An episode inherits {', '.join(not_allowed)} from its series; change the "
                "series instead."
                if project.is_cartoon
                else f"A narration project has no {', '.join(not_allowed)} setting."
            ),
            {"fields": not_allowed},
        )
    cleared = sorted(
        name for name, value in changes.items() if value is None and name not in TRACK_FIELDS
    )
    if cleared and not project.is_cartoon:
        raise InvalidInputError(
            f"A narration project needs {', '.join(cleared)}.", {"fields": cleared}
        )
    changed = {name: value for name, value in changes.items() if getattr(project, name) != value}
    locked = sorted(set(changed) & LOCKED_AFTER_SCRIPT_FIELDS)
    if locked and project.scenes:
        raise InvalidTransitionError(
            f"Cannot change {', '.join(locked)} after the script exists.",
            details={"fields": locked},
        )
    invalidations: list[Invalidation] = []
    if subjects is not None:
        if not project.is_cartoon and subjects != _sent_subjects(project):
            await check_no_script_job(session, project)
        invalidations += replace_subjects(project, subjects)
    if pronunciations is not None:
        if project.is_cartoon:
            raise InvalidInputError(
                "An episode uses its series' pronunciation list; change the series instead.",
                {"fields": ["pronunciations"]},
            )
        words = changed_words(project.pronunciations or [], pronunciations)
        speech = [
            scene.current_audio for scene in project.scenes if contains_any(scene.narration, words)
        ]
        if any(audio is not None for audio in speech):
            invalidations += apply_voice_change(
                project, speech, InvalidationReason.pronunciation_changed
            )
        project.pronunciations = pronunciations
    is_voice_changed = bool(set(changed) & VOICE_FIELDS)
    if "tts_provider" in changed:
        # M28: the narrator gets a voice of the new provider (visible when not chosen).
        changed.pop("voice_name", None)
        invalidations = await change_project_provider(
            project,
            changed.pop("tts_provider"),
            narrator_voice=changes.get("voice_name"),
            tts_providers=tts_providers,
            session=session,
        )
    elif "voice_name" in changed:
        tts_providers.check_voice(effective_settings(project).tts_provider, changed["voice_name"])
    if set(changed) & SPEECH_FIELDS:
        invalidations += apply_voice_change(
            project, [scene.current_audio for scene in project.scenes]
        )
    music = {name: changed.pop(name) for name in list(changed) if name in EPISODE_MUSIC_FIELDS}
    if music:
        invalidations += apply_project_music(project, music)
    for name, value in changed.items():
        setattr(project, name, value)
    if is_voice_changed:
        await sync_designed_voices(session)
    await session.commit()
    return project, invalidations


async def delete_project(
    session: AsyncSession, project_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete the project and its folder; 409 while any of its jobs is queued or running.

    An episode also leaves its compilations (their renders go to draft); 409 while a ZIP
    export or a compilation render of its series is in progress (they read its render).
    """
    series_id = await session.scalar(select(Project.series_id).where(Project.id == project_id))
    if series_id is not None:
        # Lock order: the series before its episode.
        await get_series(session, series_id, for_update=True)
        if await has_active_export_job(session, series_id):
            raise InvalidTransitionError(
                "The series is being exported; wait until it finishes to delete an episode.",
                details={"project_id": str(project_id)},
            )
    project = await get_project(session, project_id, for_update=True)
    if await has_active_job(session, project.id):
        raise InvalidTransitionError(
            "The project has jobs in progress; wait until they finish to delete it.",
            details={"project_id": str(project.id)},
        )
    if project.is_cartoon:
        await invalidate_compilations_of(session, project.id)
    await session.delete(project)
    await sync_designed_voices(session)
    await session.commit()
    await storage.remove_dir(project_dir_path(project_id))


async def advance_project(session: AsyncSession, project_id: uuid.UUID) -> Project:
    """The "Continue" button: move one stage forward if the current stage's gate is met."""
    project = await get_project(session, project_id, for_update=True)
    advance_stage(project)
    await session.commit()
    return project
