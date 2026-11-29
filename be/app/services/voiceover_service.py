import logging
import uuid
from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, SpeechPace, TtsProviderName
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.dialogue_line import DialogueLine
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import AppError, InvalidTransitionError, NotFoundError
from app.logging_config import log_context
from app.media.inputs import MediaInput
from app.media.probe import probe_duration_ms
from app.media.pronunciation import apply_pronunciations, with_original_text
from app.media.speech_pace import split_pace, stretch_speech, with_pace
from app.media.speech_peaks import limit_speech_peaks
from app.media.subtitles import words_to_json
from app.providers.audio_tags import tag_prefix
from app.providers.base import SynthesizedAudio, TtsProvider
from app.providers.factory import is_platform_tts
from app.services.animation_service import ClipContext, fit_clip_to_audio
from app.services.asset_versions import (
    list_versions,
    mark_failed,
    restore_version,
    start_new_version,
)
from app.services.auto_clips import start_ready_clips
from app.services.job_service import create_job
from app.services.project_loading import get_line, get_project, get_scene
from app.services.project_settings import effective_settings
from app.services.regenerate_reasons import (
    SPEECH_REASONS,
    RegenerateReason,
    check_reason,
    reason_payload,
)
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    Invalidation,
    check_driven_clip_not_generating,
    check_scenes_can_change,
    check_stage_reached,
    set_asset_status,
)
from app.services.voice_service import TtsProviders
from app.storage.local import (
    LocalStorage,
    audio_path,
    audio_words_path,
    line_audio_path,
    line_subtitle_path,
    line_words_path,
    subtitle_path,
)

logger = logging.getLogger(__name__)


# Audio depends only on the approved script, not on images, so it can be made while the
# storyboard is still being reviewed; advancing past each stage keeps its own gate.
AUDIO_FROM_STAGE = ProjectStage.storyboard


def _needs_audio(scene: Scene) -> bool:
    audio = scene.current_audio
    return audio is None or audio.status in (ContentStatus.draft, ContentStatus.failed)


async def start_audio_version(
    session: AsyncSession, project: Project, scene: Scene, *, tts_providers: TtsProviders
) -> AudioAsset:
    """Create a `generating` audio version for the scene; does not commit.

    Raises InvalidTransitionError unless the scene script is approved, while the video is
    rendering, while the scene's current audio is still generating, or when the project's
    TTS provider is not available.
    """
    if project.is_cartoon:
        raise InvalidTransitionError(
            "Episode scenes have audio per dialogue line; generate the lines' audio instead.",
            details={"scene_id": str(scene.id)},
        )
    check_scenes_can_change(project)
    tts_providers.check_available(effective_settings(project).tts_provider)
    _check_script_approved(scene)
    return await start_new_version(
        session, project, scene, AudioAsset(prompt_snapshot=scene.narration)
    )


def _check_script_approved(scene: Scene) -> None:
    if scene.script_status is not ContentStatus.approved:
        raise InvalidTransitionError(
            "Approve the scene script before generating its audio.",
            details={"scene_id": str(scene.id)},
        )


def voice_for(project: Project, line: DialogueLine) -> tuple[str, str | None]:
    """The voice ID and style instruction of a line: its character's voice (or the
    series' narrator voice) and style, plus the line's own emotion. M28: with ElevenLabs
    the line's audio tags come first (`[whispers]; ...`); Gemini never gets them."""
    settings = effective_settings(project)
    if line.character_id is None:
        voice, base_style = settings.voice_name, settings.narration_style
        pace = settings.speech_pace
    else:
        character = next(item for item in project.cast if item.id == line.character_id)
        voice, base_style = character.voice_name, character.voice_style
        pace = character.speech_pace
    tags = (
        tag_prefix(line.audio_tags) if settings.tts_provider is TtsProviderName.elevenlabs else ""
    )
    style = "; ".join(part.strip() for part in (tags, base_style, line.style) if part.strip())
    # M37: the pace last, so the style snapshot records it.
    return voice, with_pace(style, pace) or None


def narrator_style(project: Project) -> str:
    """M37: a narration project's narration style with its pace sentence."""
    settings = effective_settings(project)
    return with_pace(settings.narration_style, settings.speech_pace)


def tts_job_options(project: Project) -> tuple[dict[str, str], bool]:
    """What a TTS job of the project carries (M28): its provider in the payload (cost
    estimate), and whether the platform pays (ElevenLabs: role checked, no key)."""
    provider = effective_settings(project).tts_provider
    return {"tts_provider": provider.value}, is_platform_tts(provider)


async def start_line_audio_version(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    line: DialogueLine,
    *,
    tts_providers: TtsProviders,
) -> LineAudioAsset:
    """Create a `generating` audio version for a dialogue line; does not commit.

    The text, voice, and style are snapshotted now. Raises InvalidTransitionError unless
    the scene script is approved, while the video is rendering, while the line's current
    audio is generating, or when the series' TTS provider is not available.
    """
    check_scenes_can_change(project)
    tts_providers.check_available(effective_settings(project).tts_provider)
    _check_script_approved(scene)
    voice, style = voice_for(project, line)
    asset = LineAudioAsset(prompt_snapshot=line.text, voice_snapshot=voice, style_snapshot=style)
    return await start_new_version(session, project, line, asset)


def _needs_line_audio(line: DialogueLine) -> bool:
    audio = line.current_audio
    return audio is None or audio.status in (ContentStatus.draft, ContentStatus.failed)


async def queue_audio(
    session: AsyncSession,
    project: Project,
    *,
    tts_providers: TtsProviders,
    include_existing: bool = False,
    estimator: CostEstimator = FREE,
) -> list[Job]:
    """Queue an audio job per scene lacking audio; commits. `project` must be locked.

    With `include_existing`, every scene gets a new version (e.g. after a voice or
    narration style change); this is rejected while any scene's audio or the render is
    generating.
    """
    check_stage_reached(project, AUDIO_FROM_STAGE)
    tts_providers.check_available(effective_settings(project).tts_provider)
    if project.is_cartoon:
        return await _queue_line_audio(
            session,
            project,
            tts_providers=tts_providers,
            include_existing=include_existing,
            estimator=estimator,
        )
    if include_existing:
        check_scenes_can_change(project)
        _check_no_audio_generating(project)
        scenes = list(project.scenes)
    else:
        scenes = [scene for scene in project.scenes if _needs_audio(scene)]
    if not scenes:
        raise InvalidTransitionError(
            "The project has no scenes." if include_existing else "Every scene already has audio."
        )
    jobs = [
        _audio_job(
            session,
            project,
            await start_audio_version(session, project, scene, tts_providers=tts_providers),
        )
        for scene in scenes
    ]
    await reserve(session, project.series, jobs, estimator)
    await session.commit()
    return jobs


async def _queue_line_audio(
    session: AsyncSession,
    project: Project,
    *,
    tts_providers: TtsProviders,
    include_existing: bool,
    estimator: CostEstimator,
) -> list[Job]:
    """`queue_audio` for an episode: one job per line (lacking audio, or every line)."""
    pairs = [(scene, line) for scene in project.scenes for line in scene.lines]
    if include_existing:
        check_scenes_can_change(project)
        generating = [
            line
            for _, line in pairs
            if line.current_audio is not None
            and line.current_audio.status is ContentStatus.generating
        ]
        if generating:
            raise InvalidTransitionError(
                "Audio is still being generated; wait until it finishes.",
                details={"line_ids": [str(line.id) for line in generating]},
            )
    else:
        pairs = [(scene, line) for scene, line in pairs if _needs_line_audio(line)]
    if not pairs:
        raise InvalidTransitionError(
            "The project has no lines." if include_existing else "Every line already has audio."
        )
    jobs = [
        _line_audio_job(
            session,
            project,
            scene,
            await start_line_audio_version(
                session, project, scene, line, tts_providers=tts_providers
            ),
        )
        for scene, line in pairs
    ]
    await reserve(session, project.series, jobs, estimator)
    await session.commit()
    return jobs


async def queue_line_audio_regeneration(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    line: DialogueLine,
    *,
    tts_providers: TtsProviders,
    estimator: CostEstimator = FREE,
    reason: RegenerateReason | None = None,
) -> Job:
    """Queue a new audio version for one line; commits. `project` must be locked. M33: a
    `reason` is kept on the job only (TTS has no correction input)."""
    check_stage_reached(project, AUDIO_FROM_STAGE)
    check_reason(reason, SPEECH_REASONS, "speech")
    asset = await start_line_audio_version(
        session, project, scene, line, tts_providers=tts_providers
    )
    job = _line_audio_job(session, project, scene, asset)
    job.payload = {**job.payload, **reason_payload(reason)}
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


def _line_audio_job(
    session: AsyncSession, project: Project, scene: Scene, asset: LineAudioAsset
) -> Job:
    payload, platform_engine = tts_job_options(project)
    return create_job(
        session,
        project,
        JobType.generate_line_audio,
        target_id=asset.id,
        payload={
            "scene_id": str(scene.id),
            "line_id": str(asset.line_id),
            "version": asset.version,
            **payload,
            **speech_inputs(
                project,
                asset.prompt_snapshot or "",
                voice=asset.voice_snapshot,
                style=asset.style_snapshot,
            ),
        },
        platform_engine=platform_engine,
    )


def speech_inputs(
    project: Project, text: str, *, voice: str | None = None, style: str | None = None
) -> dict[str, str]:
    """M36: the voice, style, and respelled text a speech job is made with (narration: the
    project's narrator)."""
    settings = effective_settings(project)
    return {
        "voice": voice if voice is not None else settings.voice_name,
        "style": style if style is not None else narrator_style(project),
        "spoken": apply_pronunciations(
            text, [{"word": w, "say": s} for w, s in settings.pronunciations]
        ),
    }


async def speak(
    tts_provider: TtsProvider,
    *,
    text: str,
    voice: str,
    style: str | None,
    pronunciations: Sequence[tuple[str, str]],
    provider_name: TtsProviderName = TtsProviderName.gemini,
) -> SynthesizedAudio:
    """M36: the TTS call with the pronunciation list applied to the text sent only; the
    subtitles and word times come back in the original words. M37: ElevenLabs gets the
    style without its pace sentence and the speech is time-stretched to the pace. Release
    1.9: a file whose true peak is over the limit is limited to it (same length), so stored
    speech never clips."""
    spoken = apply_pronunciations(text, [{"word": w, "say": s} for w, s in pronunciations])
    pace = SpeechPace.normal
    if provider_name is TtsProviderName.elevenlabs:
        style, pace = split_pace(style)
    audio = await tts_provider.synthesize(text=spoken, voice=voice, style=style)
    audio = await stretch_speech(audio, spoken, pace)
    audio = replace(audio, audio_mp3=await limit_speech_peaks(audio.audio_mp3))
    return audio if spoken == text else with_original_text(audio, text)


async def produce_line_audio(
    project: Project, asset: LineAudioAsset, *, tts_provider: TtsProvider
) -> SynthesizedAudio:
    """The TTS call for one line audio version, from its snapshots; touches no database
    state. `tts_provider` must be the series' provider."""
    with log_context(project_id=str(project.id)):
        return await speak(
            tts_provider,
            text=asset.prompt_snapshot or "",
            voice=asset.voice_snapshot or effective_settings(project).voice_name,
            style=asset.style_snapshot or None,
            pronunciations=effective_settings(project).pronunciations,
            provider_name=effective_settings(project).tts_provider,
        )


async def save_line_audio(
    project: Project,
    scene: Scene,
    asset: LineAudioAsset,
    audio: SynthesizedAudio,
    storage: LocalStorage,
) -> None:
    """Write MP3 + SRT (removing a crashed attempt's leftovers), measure the duration, and
    move to `pending_approval`."""
    relative_audio_path = line_audio_path(project.id, scene.id, asset.line_id, asset.version)
    relative_subtitle_path = line_subtitle_path(project.id, scene.id, asset.line_id, asset.version)
    relative_words_path = line_words_path(project.id, scene.id, asset.line_id, asset.version)
    if asset.file_path is None:
        await storage.remove_orphan_file(relative_audio_path)
        await storage.remove_orphan_file(relative_subtitle_path)
        await storage.remove_orphan_file(relative_words_path)
    await storage.write_bytes(relative_audio_path, audio.audio_mp3)
    await storage.write_text(relative_subtitle_path, audio.subtitles_srt)
    asset.file_path = relative_audio_path
    asset.subtitle_path = relative_subtitle_path
    asset.words_path = await _save_words(storage, relative_words_path, audio)
    asset.duration_ms = await _speech_duration_ms(audio, storage.media_input(relative_audio_path))
    set_asset_status(project, asset, ContentStatus.pending_approval)


async def _speech_duration_ms(audio: SynthesizedAudio, path: MediaInput) -> int:
    """The engine's exact length (Gemini: its WAV's), else the stored file measured."""
    return audio.duration_ms if audio.duration_ms is not None else await probe_duration_ms(path)


async def _save_words(
    storage: LocalStorage, relative_path: str, audio: SynthesizedAudio
) -> str | None:
    """M28: the engine's word timings next to the audio (captions use them); None without."""
    if not audio.words:
        return None
    await storage.write_text(relative_path, words_to_json(audio.words))
    return relative_path


async def generate_line_audio(
    session: AsyncSession,
    project: Project,
    *,
    tts_providers: TtsProviders,
    storage: LocalStorage,
) -> list[LineAudioAsset]:
    """A new audio version for every line of every scene, one at a time (CLI).

    Failed lines end as `failed` with `error_message`; commits after each step.
    """
    assets: list[LineAudioAsset] = []
    for scene in project.scenes:
        _check_script_approved(scene)
    for scene in project.scenes:
        for line in scene.lines:
            asset = await start_line_audio_version(
                session, project, scene, line, tts_providers=tts_providers
            )
            await session.commit()
            assets.append(asset)
            try:
                audio = await produce_line_audio(
                    project,
                    asset,
                    tts_provider=tts_providers.provider(effective_settings(project).tts_provider),
                )
                await save_line_audio(project, scene, asset, audio, storage)
            except Exception as error:
                logger.warning("Line audio generation failed: %s", error)
                mark_failed(project, asset, error)
                await session.commit()
                if not isinstance(error, AppError):
                    raise
                continue
            await session.commit()
    return assets


def approve_line_audio(project: Project, line: DialogueLine) -> None:
    audio = line.current_audio
    if audio is None:
        raise NotFoundError("The line has no audio.", {"line_id": str(line.id)})
    set_asset_status(project, audio, ContentStatus.approved)


def _fit_clip(project: Project, scene: Scene, clip_context: ClipContext | None) -> None:
    """Once all of the scene's speech is approved, a clip its new length no longer fits goes
    to draft (`audio_duration_changed`)."""
    if clip_context is None:
        return
    speech = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    if speech and all(
        audio is not None and audio.status is ContentStatus.approved for audio in speech
    ):
        fit_clip_to_audio(project, scene, clip_context)


async def approve_line(
    session: AsyncSession, line_id: uuid.UUID, *, clip_context: ClipContext | None = None
) -> tuple[Project, Scene, DialogueLine]:
    project, scene, line = await get_line(session, line_id, for_update=True)
    approve_line_audio(project, line)
    _fit_clip(project, scene, clip_context)
    await start_ready_clips(session, project, [scene], clip_context)
    await session.commit()
    return project, scene, line


async def approve_scene_lines(
    session: AsyncSession, scene_id: uuid.UUID, *, clip_context: ClipContext | None = None
) -> tuple[Project, Scene]:
    """Approve every line audio of the scene that waits for review; 409 if none does."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    pending = [
        line
        for line in scene.lines
        if line.current_audio is not None
        and line.current_audio.status is ContentStatus.pending_approval
    ]
    if not pending:
        raise InvalidTransitionError(
            "No line audio of this scene waits for approval.", {"scene_id": str(scene.id)}
        )
    for line in pending:
        approve_line_audio(project, line)
    _fit_clip(project, scene, clip_context)
    await start_ready_clips(session, project, [scene], clip_context)
    await session.commit()
    return project, scene


async def approve_pending_audio(
    session: AsyncSession, project_id: uuid.UUID, *, clip_context: ClipContext | None = None
) -> Project:
    """Approve every scene audio (episode: every line audio) that waits for review, scene by
    scene as the single approvals do (a clip the new length no longer fits goes to draft);
    409 if none waits."""
    project = await get_project(session, project_id, for_update=True)
    pending = ContentStatus.pending_approval
    approved_any = False
    for scene in project.scenes:
        if project.is_cartoon:
            lines = [
                line
                for line in scene.lines
                if line.current_audio is not None and line.current_audio.status is pending
            ]
            for line in lines:
                approve_line_audio(project, line)
            changed = bool(lines)
        else:
            changed = scene.current_audio is not None and scene.current_audio.status is pending
            if changed:
                approve_audio(project, scene)
        if changed:
            approved_any = True
            _fit_clip(project, scene, clip_context)
            await start_ready_clips(session, project, [scene], clip_context)
    if not approved_any:
        raise InvalidTransitionError(
            "No audio of this project waits for approval.", {"project_id": str(project.id)}
        )
    await session.commit()
    return project


async def list_line_audio(session: AsyncSession, line_id: uuid.UUID) -> list[LineAudioAsset]:
    """Every audio version of the line, newest first."""
    _, _, line = await get_line(session, line_id)
    return await list_versions(session, LineAudioAsset, line.id)


def _check_no_audio_generating(project: Project) -> None:
    generating = [
        scene
        for scene in project.scenes
        if scene.current_audio is not None
        and scene.current_audio.status is ContentStatus.generating
    ]
    if generating:
        raise InvalidTransitionError(
            "Audio is still being generated; wait until it finishes.",
            details={"scene_ids": [str(scene.id) for scene in generating]},
        )


async def queue_audio_regeneration(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    *,
    tts_providers: TtsProviders,
    estimator: CostEstimator = FREE,
    reason: RegenerateReason | None = None,
) -> Job:
    """Queue a new audio version for one scene; commits. `project` must be locked. M33: a
    `reason` is kept on the job only (TTS has no correction input)."""
    check_stage_reached(project, AUDIO_FROM_STAGE)
    check_reason(reason, SPEECH_REASONS, "speech")
    job = _audio_job(
        session,
        project,
        await start_audio_version(session, project, scene, tts_providers=tts_providers),
    )
    job.payload = {**job.payload, **reason_payload(reason)}
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


async def start_speech_regeneration(
    session: AsyncSession,
    project: Project,
    asset: AudioAsset | LineAudioAsset,
    *,
    tts_providers: TtsProviders,
) -> tuple[AudioAsset | LineAudioAsset, Job]:
    """M33: a new `generating` version of the same scene's or line's speech and its job
    (quality mode's automatic redo); neither reserves nor commits. Raises
    InvalidTransitionError as a regeneration would."""
    if isinstance(asset, AudioAsset):
        scene = next(scene for scene in project.scenes if scene.id == asset.scene_id)
        audio = await start_audio_version(session, project, scene, tts_providers=tts_providers)
        return audio, _audio_job(session, project, audio)
    scene, line = next(
        (scene, line)
        for scene in project.scenes
        for line in scene.lines
        if line.id == asset.line_id
    )
    line_audio = await start_line_audio_version(
        session, project, scene, line, tts_providers=tts_providers
    )
    return line_audio, _line_audio_job(session, project, scene, line_audio)


def _audio_job(session: AsyncSession, project: Project, asset: AudioAsset) -> Job:
    payload, platform_engine = tts_job_options(project)
    return create_job(
        session,
        project,
        JobType.generate_audio,
        target_id=asset.id,
        payload={
            "scene_id": str(asset.scene_id),
            "version": asset.version,
            **payload,
            # M36: what the speech is made from ("Use this version again" compares it).
            **speech_inputs(project, asset.prompt_snapshot or ""),
        },
        platform_engine=platform_engine,
    )


async def produce_audio(
    project: Project, scene: Scene, asset: AudioAsset, *, tts_provider: TtsProvider
) -> SynthesizedAudio:
    """The TTS call for one audio version with the project's voice and narration style;
    touches no database state. `tts_provider` must be the project's own provider."""
    settings = effective_settings(project)
    with log_context(project_id=str(project.id), scene_id=str(scene.id)):
        return await speak(
            tts_provider,
            text=asset.prompt_snapshot or scene.narration,
            voice=settings.voice_name,
            style=narrator_style(project) or None,
            pronunciations=settings.pronunciations,
            provider_name=settings.tts_provider,
        )


async def save_audio(
    project: Project,
    scene: Scene,
    asset: AudioAsset,
    audio: SynthesizedAudio,
    storage: LocalStorage,
) -> None:
    """Write MP3 + SRT (removing a crashed attempt's leftovers), measure the duration, and
    move to `pending_approval`."""
    relative_audio_path = audio_path(project.id, scene.id, asset.version)
    relative_subtitle_path = subtitle_path(project.id, scene.id, asset.version)
    relative_words_path = audio_words_path(project.id, scene.id, asset.version)
    if asset.file_path is None:
        await storage.remove_orphan_file(relative_audio_path)
        await storage.remove_orphan_file(relative_subtitle_path)
        await storage.remove_orphan_file(relative_words_path)
    await storage.write_bytes(relative_audio_path, audio.audio_mp3)
    await storage.write_text(relative_subtitle_path, audio.subtitles_srt)
    asset.file_path = relative_audio_path
    asset.subtitle_path = relative_subtitle_path
    asset.words_path = await _save_words(storage, relative_words_path, audio)
    asset.duration_ms = await _speech_duration_ms(audio, storage.media_input(relative_audio_path))
    set_asset_status(project, asset, ContentStatus.pending_approval)


async def generate_audio(
    session: AsyncSession,
    project: Project,
    scenes: list[Scene],
    *,
    tts_providers: TtsProviders,
    storage: LocalStorage,
) -> list[AudioAsset]:
    """Create a new audio version (MP3 + SRT + duration) per scene, one scene at a time (CLI).

    Failed scenes end as `failed` with `error_message`; commits after each step.
    """
    for scene in scenes:
        if scene.script_status is not ContentStatus.approved:
            raise InvalidTransitionError(
                "Approve the scene script before generating its audio.",
                details={"scene_id": str(scene.id)},
            )

    assets: list[AudioAsset] = []
    for scene in scenes:
        with log_context(project_id=str(project.id), scene_id=str(scene.id)):
            asset = await start_audio_version(session, project, scene, tts_providers=tts_providers)
            await session.commit()
            assets.append(asset)
            try:
                audio = await produce_audio(
                    project,
                    scene,
                    asset,
                    tts_provider=tts_providers.provider(effective_settings(project).tts_provider),
                )
                await save_audio(project, scene, asset, audio, storage)
            except Exception as error:
                logger.warning("Audio generation failed: %s", error)
                mark_failed(project, asset, error)
                await session.commit()
                if not isinstance(error, AppError):
                    raise
                continue
            await session.commit()
    return assets


def approve_audio(project: Project, scene: Scene) -> None:
    audio = scene.current_audio
    if audio is None:
        raise NotFoundError("The scene has no audio.", {"scene_id": str(scene.id)})
    set_asset_status(project, audio, ContentStatus.approved)


async def approve_scene_audio(
    session: AsyncSession, scene_id: uuid.UUID, *, clip_context: ClipContext | None = None
) -> tuple[Project, Scene]:
    project, scene = await get_scene(session, scene_id, for_update=True)
    approve_audio(project, scene)
    _fit_clip(project, scene, clip_context)
    await start_ready_clips(session, project, [scene], clip_context)
    await session.commit()
    return project, scene


# --- M36: version history of scene audio and line audio -----------------------------------


async def list_scene_audio(session: AsyncSession, scene_id: uuid.UUID) -> list[AudioAsset]:
    """Every audio version of a narration scene, newest first."""
    _, scene = await get_scene(session, scene_id)
    return await list_versions(session, AudioAsset, scene.id)


def _check_can_restore_speech(project: Project, scene: Scene) -> None:
    check_stage_reached(project, AUDIO_FROM_STAGE)
    check_scenes_can_change(project)
    _check_script_approved(scene)
    # The lips of a lip-sync clip being made follow the current speech (M25).
    check_driven_clip_not_generating(scene)


async def restore_scene_audio(
    session: AsyncSession, scene_id: uuid.UUID, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older audio version of a narration scene current again, back in review;
    commits. The previous one is invalidated like on regenerate; when it is approved, the
    rules of new audio apply (the clip length, a lip-sync clip's speech). 404 for another
    scene's version; 409 as a regeneration would be, and for an episode scene."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    audio = await session.get(AudioAsset, asset_id, populate_existing=True)
    if audio is None or audio.scene_id != scene.id:
        raise NotFoundError(
            "Audio version not found for this scene.",
            {"scene_id": str(scene_id), "asset_id": str(asset_id)},
        )
    _check_can_restore_speech(project, scene)
    invalidations = await restore_version(session, project, scene, audio)
    await session.commit()
    return invalidations


async def restore_line_audio(
    session: AsyncSession, line_id: uuid.UUID, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older audio version of a line current again, back in review; commits (as
    `restore_scene_audio`)."""
    project, scene, line = await get_line(session, line_id, for_update=True)
    audio = await session.get(LineAudioAsset, asset_id, populate_existing=True)
    if audio is None or audio.line_id != line.id:
        raise NotFoundError(
            "Audio version not found for this line.",
            {"line_id": str(line_id), "asset_id": str(asset_id)},
        )
    _check_can_restore_speech(project, scene)
    invalidations = await restore_version(session, project, line, audio)
    await session.commit()
    return invalidations
