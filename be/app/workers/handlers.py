"""job_type -> handler. Handlers glue a claimed job to the stage services.

Pattern for every handler:
1. Load the target; if it is no longer waiting for this job (already finished, or gone),
   return without doing anything. This makes handlers idempotent.
2. End the read transaction, then run the slow provider / ffmpeg call without holding a
   database lock.
3. Reload the project (character designs: the series scope) with a row lock, check the
   target is still waiting, and save.
The runner commits the saved result and the job's `succeeded` status in one transaction,
and handles every exception (see `runner.py`).
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    DEFAULT_GEMINI_PRICES,
    GeminiPriceTable,
    Settings,
)
from app.db.enums import ContentStatus, JobType, TtsProviderName
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
)
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.user import User
from app.errors import InvalidTransitionError, JobFailed
from app.media.ambience import AmbienceMix
from app.media.captions import CaptionStyle
from app.media.loudness import LoudnessTargets
from app.media.music import MusicMix
from app.media.thumbnails import make_thumbnail
from app.providers.base import (
    GeneratedImage,
    ImageProvider,
    MusicProvider,
    TextProvider,
    UrlFetcher,
    VoiceDesigner,
)
from app.providers.factory import (
    UnavailableTextProvider,
    create_image_provider,
    create_music_provider,
    create_text_provider,
    create_voice_designer,
    server_key,
)
from app.providers.gemini_voice_design import UnavailableVoiceDesigner
from app.providers.placeholder_music import PlaceholderMusicProvider
from app.providers.placeholder_video import PlaceholderVideoProvider
from app.providers.web_page import HttpUrlFetcher
from app.security.envelope import MasterKeys
from app.services import (
    ambience_service,
    animation_service,
    audio_review,
    character_drafting,
    character_photos,
    character_regions,
    character_service,
    clip_review,
    design_description,
    dubbing_service,
    email_service,
    export_service,
    image_review,
    job_service,
    music_service,
    publish_service,
    render_service,
    scene_rewrite_service,
    script_service,
    short_service,
    speech_rate,
    storyboard_service,
    voice_design_service,
    voice_sample_service,
    voiceover_service,
)
from app.services.animation_service import AnimationSettings
from app.services.audio_review import AudioReviewSettings
from app.services.generation_access import (
    PLATFORM_ENGINE_NOT_ALLOWED_REASON,
    GenerationAccess,
    is_platform_engine_job,
    may_use_platform_engines,
)
from app.services.job_cancel import check_not_cancelled
from app.services.progress import PERCENT_COMPLETE, ProgressThrottle
from app.services.project_loading import get_project, get_series, get_series_scope
from app.services.project_settings import effective_settings
from app.services.render_service import DialogueGaps
from app.services.script_source import ScriptSource
from app.services.spending import CostEstimator
from app.services.state_machine import SeriesScope
from app.services.video_pricing import VideoPricing
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.storage.r2 import create_storage
from app.workers.ambience_handler import run_ambience_job
from app.workers.camera_clip_handler import run_camera_clip_job
from app.workers.clip_import_handler import run_import_clip_job
from app.workers.trim_clip_handler import run_trim_clip_job
from app.workers.video_handler import run_clip_job

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobContext:
    text_provider: TextProvider
    image_provider: ImageProvider
    tts_providers: TtsProviders
    storage: LocalStorage
    # Image jobs share IMAGE_CONCURRENCY on top of the runner's own limit.
    image_semaphore: asyncio.Semaphore
    max_character_references: int = storyboard_service.DEFAULT_MAX_CHARACTER_REFERENCES
    dialogue_gaps: DialogueGaps = field(default_factory=DialogueGaps)
    voice_designer: VoiceDesigner = field(
        default_factory=lambda: UnavailableVoiceDesigner("not configured")
    )
    voice_design_limits: voice_design_service.VoiceDesignLimits = field(
        default_factory=lambda: voice_design_service.VoiceDesignLimits(
            max_stored_voices=200, candidate_max_age_days=7
        )
    )
    gemini_prices: GeminiPriceTable = field(default_factory=lambda: DEFAULT_GEMINI_PRICES)
    video_providers: VideoProviders = field(
        default_factory=lambda: VideoProviders.only(PlaceholderVideoProvider())
    )
    animation: AnimationSettings = field(default_factory=AnimationSettings)
    video_pricing: VideoPricing = field(default_factory=VideoPricing)
    loudness: LoudnessTargets = field(default_factory=LoudnessTargets)
    ambience: AmbienceMix = field(default_factory=AmbienceMix)
    # The loudness every generated or uploaded clip sound is stored at.
    ambience_reference: LoudnessTargets = field(
        default_factory=lambda: ambience_service.AMBIENCE_REFERENCE
    )
    music_provider: MusicProvider = field(default_factory=PlaceholderMusicProvider)
    music_mix: MusicMix = field(default_factory=MusicMix)
    # Reads the web page a script is based on (free; guarded against non-public addresses).
    url_fetcher: UrlFetcher = field(default_factory=HttpUrlFetcher)
    music_max_duration_seconds: int = music_service.DEFAULT_MAX_DURATION_SECONDS
    suggestion_limits: character_drafting.SuggestionLimits = field(
        default_factory=lambda: character_drafting.SuggestionLimits(count=3, sample_max_chars=160)
    )
    # M32: the script job's review pass and the check of every generated scene image (off
    # here, for tests with fakes; the runner takes them from the settings), and the
    # estimates of the work a job queues by itself (the image check).
    script_review_pass: bool = False
    image_review_enabled: bool = False
    # M33: the speech checks (off here too) and their pitch threshold.
    audio_review: AudioReviewSettings = field(
        default_factory=lambda: AudioReviewSettings(is_enabled=False)
    )
    clip_review_enabled: bool = False
    cost_estimator: CostEstimator = field(default_factory=CostEstimator.free)
    # How the runner gives each job its owner's providers (M22); None keeps the providers
    # above for every job (tests with fakes).
    key_binding: "KeyBinding | None" = None
    # The user's key this job's providers are paid with (None: the server's development
    # key or none); designed voices record it.
    api_key_id: uuid.UUID | None = None

    @property
    def voice_design_unavailable_reason(self) -> str | None:
        designer = self.voice_designer
        return designer.reason if isinstance(designer, UnavailableVoiceDesigner) else None

    @classmethod
    def from_settings(cls, settings: Settings) -> "JobContext":
        """The runner's context: providers with the server's development key (none in
        production); each job then gets its owner's (`bind_owner_key`)."""
        api_key = server_key(settings)
        return cls(
            text_provider=create_text_provider(settings, api_key),
            image_provider=create_image_provider(settings, api_key),
            tts_providers=TtsProviders.from_settings(settings, api_key),
            storage=create_storage(settings),
            image_semaphore=asyncio.Semaphore(settings.image_concurrency),
            max_character_references=settings.image_max_character_references,
            dialogue_gaps=DialogueGaps(
                same_speaker_ms=settings.dialogue_line_gap_ms,
                speaker_change_ms=settings.dialogue_speaker_change_gap_ms,
            ),
            voice_designer=create_voice_designer(settings, api_key),
            voice_design_limits=voice_design_service.VoiceDesignLimits(
                max_stored_voices=settings.voice_design_max_stored_voices,
                candidate_max_age_days=settings.voice_candidate_max_age_days,
            ),
            gemini_prices=settings.gemini_prices,
            video_providers=VideoProviders.from_settings(settings),
            animation=AnimationSettings.from_settings(settings),
            video_pricing=VideoPricing.from_settings(settings),
            ambience=ambience_mix(settings),
            ambience_reference=ambience_service.ambience_reference(settings),
            music_provider=create_music_provider(settings, api_key),
            music_mix=music_mix(settings),
            music_max_duration_seconds=settings.music_max_duration_seconds,
            loudness=LoudnessTargets(
                integrated_lufs=settings.loudness_target_lufs,
                true_peak_dbtp=settings.loudness_true_peak_dbtp,
                loudness_range_lu=settings.loudness_range_lu,
            ),
            suggestion_limits=character_drafting.SuggestionLimits(
                count=settings.voice_suggestion_count,
                sample_max_chars=settings.voice_sample_max_chars,
            ),
            script_review_pass=settings.script_review_pass,
            image_review_enabled=settings.image_review_enabled,
            audio_review=AudioReviewSettings(
                is_enabled=settings.audio_review_enabled,
                threshold_percent=settings.voice_pitch_threshold_percent,
            ),
            clip_review_enabled=settings.clip_review_enabled,
            cost_estimator=CostEstimator.from_settings(settings),
            key_binding=KeyBinding(settings=settings, master_keys=settings.master_keys()),
        )


@dataclass(frozen=True)
class KeyBinding:
    settings: Settings
    master_keys: MasterKeys | None


async def bind_owner_key(session: AsyncSession, job: Job, context: JobContext) -> JobContext:
    """The context for one job. M42: the platform pays for every job (its key is in the
    shared context), so this only checks a platform engine's role again when it runs
    (M25; every AI and lip-sync clip, ElevenLabs)."""
    binding = context.key_binding
    if binding is None:
        return context
    if is_platform_engine_job(job):
        owner = await session.get(User, job.owner_id)
        if not may_use_platform_engines(
            binding.settings, owner.role if owner is not None else None
        ):
            # M25: the role is checked again when the platform pays, not only when queued.
            raise JobFailed(PLATFORM_ENGINE_NOT_ALLOWED_REASON, {"reason": "engine_not_allowed"})
    return context


JobHandler = Callable[[AsyncSession, Job, JobContext], Awaitable[None]]


def _project_id(job: Job) -> uuid.UUID:
    if job.project_id is None:
        raise ValueError(f"Job {job.id} ({job.job_type}) has no project.")
    return job.project_id


def _series_id(job: Job) -> uuid.UUID:
    if job.series_id is None:
        raise ValueError(f"Job {job.id} ({job.job_type}) has no series.")
    return job.series_id


async def _waiting_asset[
    AssetT: (ImageAsset, AudioAsset, RenderAsset, CharacterDesignAsset, LineAudioAsset)
](session: AsyncSession, job: Job, model: type[AssetT]) -> AssetT | None:
    if job.target_id is None:
        return None
    asset = await session.get(model, job.target_id, populate_existing=True)
    if asset is None or asset.status is not ContentStatus.generating or not asset.is_current:
        return None
    return asset


async def _load_waiting_target[AssetT: (ImageAsset, AudioAsset, RenderAsset, LineAudioAsset)](
    session: AsyncSession, job: Job, model: type[AssetT], *, for_update: bool = False
) -> tuple[Project, AssetT] | None:
    """The project and the job's target asset, or None if the asset no longer waits for it."""
    project = await get_project(session, _project_id(job), for_update=for_update)
    asset = await _waiting_asset(session, job, model)
    return (project, asset) if asset is not None else None


async def _load_waiting_design(
    session: AsyncSession, job: Job, *, for_update: bool = False
) -> tuple[SeriesScope, Character, CharacterDesignAsset] | None:
    """The series scope, the character, and the job's design version, or None if it no
    longer waits for the job."""
    scope = await get_series_scope(session, _series_id(job), for_update=for_update)
    asset = await _waiting_asset(session, job, CharacterDesignAsset)
    if asset is None:
        return None
    character = scope.character_of(asset)
    return (scope, character, asset) if character is not None else None


def _scene_of(project: Project, asset: ImageAsset | AudioAsset) -> Scene:
    return next(scene for scene in project.scenes if scene.id == asset.scene_id)


def _scene_of_line(project: Project, asset: LineAudioAsset) -> Scene:
    return next(
        scene for scene in project.scenes if any(line.id == asset.line_id for line in scene.lines)
    )


async def _may_plan_lip_sync(session: AsyncSession, job: Job, context: JobContext) -> bool:
    """M32: whether a new episode script may make its on-screen dialogue lip-sync clips:
    the server has the talking head and the job's owner may use the platform engines."""
    if not context.video_providers.has_talking_head():
        return False
    binding = context.key_binding
    if binding is None:
        return True
    owner = await session.get(User, job.owner_id)
    return may_use_platform_engines(binding.settings, owner.role if owner is not None else None)


async def handle_generate_script(session: AsyncSession, job: Job, context: JobContext) -> None:
    project = await get_project(session, _project_id(job))
    script_service.check_can_generate_script(project)
    previously = await script_service.previous_episodes(session, project)
    # M32: the speech pace of the project's voices, measured from the owner's audio.
    rate = await speech_rate.speech_rate(session, project)
    allows_lip_sync = project.is_cartoon and await _may_plan_lip_sync(session, job, context)
    await session.commit()

    source = ScriptSource.from_payload(job.payload)
    if source.url is not None:
        # The page is read when the job runs; its text is the source material.
        source = ScriptSource(text=await context.url_fetcher.fetch_text(source.url))
    written = await script_service.produce_script(
        project,
        text_provider=context.text_provider,
        previously=previously,
        source=source,
        words_per_second=rate.words_per_second,
        review=context.script_review_pass,
    )

    project = await get_project(session, _project_id(job), for_update=True)
    await script_service.save_script(
        session, project, written.script, allows_lip_sync=allows_lip_sync
    )
    job.result = {
        "words_per_second": rate.words_per_second,
        "samples": rate.samples,
        # M33: the outline the script was written from (shown on the Script page).
        "outline": written.outline.model_dump() if written.outline is not None else None,
    }


async def handle_generate_image(session: AsyncSession, job: Job, context: JobContext) -> None:
    target = await _load_waiting_target(session, job, ImageAsset)
    if target is None:
        return
    project, asset = target
    scene = _scene_of(project, asset)
    # Scene 1 (or the characters' design views) and their approval are read now, when the
    # generation starts (§8); an edit sends the version it changes instead.
    edit_of = job.payload.get("edit_of") if job.payload else None
    references = (
        await storyboard_service.load_edit_reference(
            session,
            scene,
            uuid.UUID(str(edit_of)),
            context.storage,
            source_scene_id=(
                uuid.UUID(str(job.payload["source_scene_id"]))
                if job.payload.get("source_scene_id")
                else None
            ),
        )
        if edit_of
        else await storyboard_service.load_scene_references(
            project,
            scene,
            context.storage,
            max_character_references=context.max_character_references,
        )
    )
    storyboard_service.add_prompt_note(asset, references)
    await session.commit()

    # M33: two candidates are two calls with the same prompt and references.
    images = []
    async with context.image_semaphore:
        for _ in range(storyboard_service.candidate_count(job)):
            images.append(
                await storyboard_service.produce_image(
                    project,
                    scene,
                    asset,
                    image_provider=context.image_provider,
                    references=references,
                )
            )

    # M36: thumbnails are made before the lock is taken (ffmpeg, best effort).
    thumbnails = [await make_thumbnail(image.data) for image in images]

    target = await _load_waiting_target(session, job, ImageAsset, for_update=True)
    if target is None:
        return
    project, asset = target
    scene = _scene_of(project, asset)
    await storyboard_service.save_image(
        project,
        scene,
        asset,
        images[0],
        context.storage,
        reference_snapshot=references.snapshot,
        thumbnail=thumbnails[0],
    )
    versions = [asset]
    if len(images) == 2:
        versions.append(
            await storyboard_service.save_second_candidate(
                session, project, scene, asset, images[1], context.storage, thumbnails[1]
            )
        )
    # M32: the new version is checked (best effort), when a text engine can do it.
    if context.image_review_enabled and not isinstance(
        context.text_provider, UnavailableTextProvider
    ):
        pair = [str(version.id) for version in versions] if len(versions) == 2 else None
        for version in versions:
            await image_review.queue_review(
                session,
                project,
                scene,
                version,
                estimator=context.cost_estimator,
                is_auto_fix=bool(job.payload.get("is_auto_fix")),
                candidates=pair,
            )


async def handle_generate_audio(session: AsyncSession, job: Job, context: JobContext) -> None:
    target = await _load_waiting_target(session, job, AudioAsset)
    if target is None:
        return
    project, asset = target
    scene = _scene_of(project, asset)
    sources = audio_review.pitch_sources(project, asset)
    await session.commit()

    # The project's own provider; an unavailable one fails the job with its reason.
    audio = await voiceover_service.produce_audio(
        project,
        scene,
        asset,
        tts_provider=context.tts_providers.provider(effective_settings(project).tts_provider),
    )
    pitch = await _measure_speech(audio.audio_mp3, sources, context)

    target = await _load_waiting_target(session, job, AudioAsset, for_update=True)
    if target is None:
        return
    project, asset = target
    await voiceover_service.save_audio(
        project, _scene_of(project, asset), asset, audio, context.storage
    )
    await _after_speech_saved(session, project, asset, pitch, context)


async def _measure_speech(
    data: bytes, sources: list[audio_review.PitchSource], context: JobContext
) -> dict[str, Any] | None:
    """M33: the new speech's pitch against the reference speech, before the lock (ffmpeg
    and numpy); None while the checks are off."""
    if not context.audio_review.is_enabled:
        return None
    median = await audio_review.measure_pitch(data)
    references = await audio_review.reference_medians(sources, context.storage)
    return audio_review.pitch_result(median, references, context.audio_review.threshold_percent)


async def _after_speech_saved(
    session: AsyncSession,
    project: Project,
    asset: AudioAsset | LineAudioAsset,
    pitch: dict[str, Any] | None,
    context: JobContext,
) -> None:
    if pitch is None:
        return
    await audio_review.after_speech_saved(
        session,
        project,
        asset,
        pitch=pitch,
        can_check_speech=not isinstance(context.text_provider, UnavailableTextProvider),
        estimator=context.cost_estimator,
        tts_providers=context.tts_providers,
        settings=context.audio_review,
    )


async def handle_render_video(session: AsyncSession, job: Job, context: JobContext) -> None:
    target = await _load_waiting_target(session, job, RenderAsset)
    if target is None:
        return
    project, render = target
    burn_subtitles = bool(job.payload.get("burn_subtitles", False))
    caption_style: CaptionStyle = (
        "highlight" if job.payload.get("caption_style") == "highlight" else "plain"
    )
    # The music is read now, when the render starts (like every other input).
    music = await music_service.render_music_plan(session, project, mix=context.music_mix)
    await session.commit()

    try:
        output = await render_service.produce_render(
            project,
            storage=context.storage,
            burn_subtitles=burn_subtitles,
            on_progress=_progress_reporter(session, job),
            gaps=context.dialogue_gaps,
            loudness=context.loudness,
            ambience=context.ambience,
            music=music,
            caption_style=caption_style,
            max_resolution=job.payload.get("max_resolution"),
            has_end_card=render.has_end_card,
        )
        target = await _load_waiting_target(session, job, RenderAsset, for_update=True)
        if target is None:
            return
        project, render = target
        await render_service.save_render(project, render, output, context.storage, music)
        job.progress_percent = PERCENT_COMPLETE
        # M50: "Your video is ready" (when the user waited long enough to leave).
        await email_service.queue_video_ready(
            session,
            job,
            render_id=render.id,
            is_compilation=False,
            resolution=render_service.render_resolution(
                effective_settings(project).video_resolution,
                job.payload.get("max_resolution"),
            ).value,
        )
    finally:
        await render_service.cleanup_render(project, context.storage)


async def handle_generate_character_design(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    target = await _load_waiting_design(session, job)
    if target is None:
        return
    scope, character, asset = target
    # The main design (for a turnaround view) and its approval are read now (§8).
    (
        character_references,
        style_references,
        snapshot,
    ) = await character_service.load_design_references(
        session, scope.series, character, asset, context.storage
    )
    await session.commit()

    async with context.image_semaphore:
        image = await character_service.produce_design(
            scope.series,
            asset,
            image_provider=context.image_provider,
            character_references=character_references,
            style_references=style_references,
        )
    thumbnail = await make_thumbnail(image.data)

    target = await _load_waiting_design(session, job, for_update=True)
    if target is None:
        return
    scope, character, asset = target
    await character_service.save_design(
        scope, character, asset, image, snapshot, context.storage, thumbnail
    )


async def handle_describe_character_photos(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    """M29: describe a character from the user's photos; the draft is the job's result."""
    draft = await character_photos.describe(
        session, job, text_provider=context.text_provider, storage=context.storage
    )
    job.result = draft.model_dump() if draft is not None else None


async def handle_describe_character_design(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    """M34b: write a missing look description from the approved main design."""
    written = await design_description.describe_design(
        session, job, text_provider=context.text_provider, storage=context.storage
    )
    job.result = {"visual_description": written}


async def handle_import_character_photo(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    """M29: a main design from one of the user's photos as it is (free; ffmpeg only)."""
    target = await _load_waiting_design(session, job)
    if target is None:
        return
    scope, character, asset = target
    photo_id = uuid.UUID(str(job.payload["photo_id"]))
    aspect_ratio = scope.series.aspect_ratio
    await session.commit()
    try:
        data, snapshot = await character_photos.produce_photo_design(
            character, photo_id, aspect_ratio, context.storage
        )
    except InvalidTransitionError as error:
        raise JobFailed(error.message) from error
    thumbnail = await make_thumbnail(data)

    target = await _load_waiting_design(session, job, for_update=True)
    if target is None:
        return
    scope, character, asset = target
    image = GeneratedImage(data=data, mime_type="image/jpeg")
    await character_service.save_design(
        scope, character, asset, image, snapshot, context.storage, thumbnail
    )


async def handle_generate_line_audio(session: AsyncSession, job: Job, context: JobContext) -> None:
    target = await _load_waiting_target(session, job, LineAudioAsset)
    if target is None:
        return
    project, asset = target
    sources = audio_review.pitch_sources(project, asset)
    await session.commit()

    # The series' provider; an unavailable one fails the job with its reason.
    audio = await voiceover_service.produce_line_audio(
        project,
        asset,
        tts_provider=context.tts_providers.provider(effective_settings(project).tts_provider),
    )
    pitch = await _measure_speech(audio.audio_mp3, sources, context)

    target = await _load_waiting_target(session, job, LineAudioAsset, for_update=True)
    if target is None:
        return
    project, asset = target
    await voiceover_service.save_line_audio(
        project, _scene_of_line(project, asset), asset, audio, context.storage
    )
    await _after_speech_saved(session, project, asset, pitch, context)


async def handle_preview_voice(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Speak a sample with the voice picked when the preview was queued (see payload).

    Does nothing if the character is gone.
    """
    series = await get_series(session, _series_id(job))
    character = next((item for item in series.characters if item.id == job.target_id), None)
    if character is None:
        return
    await session.commit()

    provider_name = TtsProviderName(str(job.payload["tts_provider"]))
    audio = await character_service.produce_voice_preview(
        job, tts_provider=context.tts_providers.provider(provider_name)
    )
    await character_service.save_voice_preview(series, character, job, audio, context.storage)


async def handle_design_voice(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Create a Voice Design candidate with a spoken sample (see `design_candidate`).

    Does nothing if the character is gone; the sample is spoken with Gemini TTS.
    """
    await voice_design_service.design_candidate(
        session,
        job,
        designer=context.voice_designer,
        tts_provider=context.tts_providers.provider(TtsProviderName.gemini),
        storage=context.storage,
        api_key_id=context.api_key_id,
    )


async def handle_draft_character(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Draft a character from the phrase; the draft is the job's result (nothing is
    created)."""
    draft = await character_drafting.produce_draft(
        session, job, text_provider=context.text_provider
    )
    job.result = draft.model_dump()


async def handle_sample_voice(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Speak a prebuilt voice's sample for its owner (see `voice_sample_service`); a sample
    already stored (another job made it) is not made again. The URL is the job's result."""
    if await voice_sample_service.is_job_sample_stored(job, context.storage):
        url = voice_sample_service.sample_url(
            str(job.payload["voice"]), str(job.payload["language"]), str(job.payload["engine"])
        )
    else:
        audio = await voice_sample_service.produce_sample(
            job, tts_provider=context.tts_providers.provider(TtsProviderName.gemini)
        )
        url = await voice_sample_service.save_sample(job, audio, context.storage)
    job.result = {"sample_url": url}


async def handle_rewrite_scene(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Rewrite the scene as instructed; the suggestion is the job's result (nothing is
    changed). A scene deleted meanwhile leaves no result."""
    rewrite = await scene_rewrite_service.produce_rewrite(
        session, job, text_provider=context.text_provider
    )
    job.result = rewrite.model_dump() if rewrite is not None else None


async def handle_suggest_voices(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Rank voices for the character and speak the sample with each (see
    `character_drafting`). Does nothing if the character is gone or a rerun finds the
    suggestions saved."""
    produced = await character_drafting.produce_suggestions(
        session,
        job,
        text_provider=context.text_provider,
        tts_providers=context.tts_providers,
        limits=context.suggestion_limits,
    )
    if produced is None:
        return
    await character_drafting.save_suggestions(
        session,
        job,
        produced,
        storage=context.storage,
        tts_providers=context.tts_providers,
        designer_unavailable_reason=context.voice_design_unavailable_reason,
        design_limits=context.voice_design_limits,
    )


async def handle_generate_motion_prompts(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    """Write the motion prompts of the job's scenes from their approved images."""
    await animation_service.write_motion_prompts(
        session,
        job,
        text_provider=context.text_provider,
        storage=context.storage,
        context=animation_service.ClipContext(
            video_providers=context.video_providers,
            # M36: the estimates of the clips it may start by itself (`start_clip`).
            estimator=context.cost_estimator,
            animation=context.animation,
            gaps=context.dialogue_gaps,
        ),
    )


async def handle_detect_character_regions(
    session: AsyncSession, job: Job, context: JobContext
) -> None:
    """Find the shown characters on a scene image (M26)."""
    await character_regions.detect_regions(
        session, job, text_provider=context.text_provider, storage=context.storage
    )


async def handle_review_audio(session: AsyncSession, job: Job, context: JobContext) -> None:
    """M33: transcribe a generated speech file and compare it with its text."""
    await audio_review.review_audio(
        session,
        job,
        text_provider=context.text_provider,
        storage=context.storage,
        estimator=context.cost_estimator,
        tts_providers=context.tts_providers,
        settings=context.audio_review,
    )


async def handle_review_scene_image(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Check a generated scene image and find its characters' boxes (M32)."""
    await image_review.review_image(
        session,
        job,
        text_provider=context.text_provider,
        storage=context.storage,
        estimator=context.cost_estimator,
        max_character_references=context.max_character_references,
    )


async def handle_make_camera_clip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Draw a free camera-move clip from the scene's still (budget mode)."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    await run_camera_clip_job(session, job.target_id, storage=context.storage)


async def handle_trim_clip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """M37: "Use the clean part": cut a clip version before someone walked in (free)."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    await run_trim_clip_job(
        session,
        job.target_id,
        source_clip_id=uuid.UUID(str(job.payload["source_clip_id"])),
        trim_ms=int(job.payload["trim_ms"]),
        storage=context.storage,
    )


async def handle_dub_project(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Fill a dubbed copy: the source's narration translated, its images and clips shared."""
    source_id = uuid.UUID(str(job.payload["source_project_id"]))
    language = str(job.payload["language"])
    source = await get_project(session, source_id)
    await session.commit()
    translations = await dubbing_service.produce_translations(
        source, language=language, text_provider=context.text_provider
    )
    source = await get_project(session, source_id)
    copy = await get_project(session, _project_id(job), for_update=True)
    await dubbing_service.fill_copy(session, source, copy, translations, context.storage)


async def handle_write_publish_kit(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Write the title, description, tags, and chapters of the project's video."""
    project = await get_project(session, _project_id(job))
    await session.commit()
    generated = await publish_service.produce_kit(project, text_provider=context.text_provider)
    project = await get_project(session, _project_id(job), for_update=True)
    await publish_service.save_kit(session, project, generated)


async def handle_generate_thumbnail(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Draw a thumbnail from the title and the first scene's image."""
    project = await get_project(session, _project_id(job))
    image = await publish_service.produce_thumbnail(
        session, project, image_provider=context.image_provider, storage=context.storage
    )
    project = await get_project(session, _project_id(job), for_update=True)
    await publish_service.save_thumbnail(session, project, job, image, context.storage)


async def handle_render_short(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Cut a vertical short from the project's render (free)."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no short.")
    await short_service.make_short(session, job.target_id, storage=context.storage)


async def handle_import_clip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Check and convert a video the user uploaded as a scene's clip (free)."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    await run_import_clip_job(
        session,
        job.target_id,
        storage=context.storage,
        animation=context.animation,
        reference=context.ambience_reference,
    )


async def handle_generate_clip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Start, poll, or finish the clip's paid video generations (see `video_handler`)."""
    if job.target_id is None:
        raise ValueError(f"Job {job.id} has no clip.")
    # M36: cancelled by the user: the runner cancels the RunPod operation once it fails.
    check_not_cancelled(job)
    await run_clip_job(
        session,
        job.id,
        job.target_id,
        video_providers=context.video_providers,
        storage=context.storage,
        animation=context.animation,
        pricing=context.video_pricing,
        gaps=context.dialogue_gaps,
        review_estimator=(
            context.cost_estimator if await _can_check_clips(session, job, context) else None
        ),
    )


async def _can_check_clips(session: AsyncSession, job: Job, context: JobContext) -> bool:
    """M33: whether a finished clip of this job's owner gets its check: the checks are on
    and the owner can run text work (the clip job itself is paid by the platform, so its
    context is not bound to the owner's key; the check will be)."""
    if not context.clip_review_enabled:
        return False
    binding = context.key_binding
    if binding is None:
        return not isinstance(context.text_provider, UnavailableTextProvider)
    settings = binding.settings
    has_key = bool(server_key(settings).get_secret_value())
    owner = await session.get(User, job.owner_id)
    access = GenerationAccess.from_settings(
        settings, has_key=has_key, role=owner.role if owner is not None else None
    )
    return has_key or not access.job_needs_key(JobType.review_clip, platform_engine=False)


async def handle_review_clip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """M33: check a generated clip from frames spread over it (never regenerates it)."""
    await clip_review.review_clip(
        session,
        job,
        text_provider=context.text_provider,
        storage=context.storage,
        # M37: quality mode's one automatic repair queues a clip like a regenerate.
        repair_context=animation_service.ClipContext(
            video_providers=context.video_providers,
            estimator=context.cost_estimator,
            animation=context.animation,
            gaps=context.dialogue_gaps,
        ),
    )


def _progress_reporter(session: AsyncSession, job: Job) -> Callable[[int], Awaitable[None]]:
    """Records a running job's percent in short transactions of its own (no lock held)."""

    async def report_progress(percent: int) -> None:
        try:
            await job_service.set_job_progress(session, job.id, percent)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.warning("Could not record job progress", exc_info=True)

    return ProgressThrottle(report_progress).update


async def handle_export_series_zip(session: AsyncSession, job: Job, context: JobContext) -> None:
    """ZIP every completed episode's approved render and subtitles; the file name and
    size are the job's result."""
    series, entries = await export_service.zip_entries(
        session, _series_id(job), storage=context.storage, gaps=context.dialogue_gaps
    )
    file_name = export_service.zip_file_name(series.title)
    await session.commit()

    size_bytes = await export_service.write_series_zip(
        series.id,
        job.id,
        entries,
        storage=context.storage,
        on_progress=_progress_reporter(session, job),
    )
    job.result = {
        "file_name": file_name,
        "episode_count": len(entries),
        "size_bytes": size_bytes,
    }
    job.progress_percent = PERCENT_COMPLETE
    # M50: "Your export is ready".
    await email_service.queue_export_ready(session, job)


async def handle_render_compilation(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Render a compilation (title cards drawn with ffmpeg, no paid work)."""
    target = await export_service.load_waiting_render(session, job)
    if target is None:
        return
    series, compilation, render = target
    inputs = await export_service.compilation_inputs(
        session, series, compilation, has_end_card=render.has_end_card
    )
    await session.commit()

    try:
        output = await export_service.produce_compilation(
            inputs,
            storage=context.storage,
            on_progress=_progress_reporter(session, job),
            loudness=context.loudness,
        )
        target = await export_service.load_waiting_render(session, job, for_update=True)
        if target is None:
            return
        series, compilation, render = target
        await export_service.save_compilation_render(
            series, compilation, render, inputs, output, context.storage
        )
        job.progress_percent = PERCENT_COMPLETE
        await email_service.queue_video_ready(
            session,
            job,
            render_id=render.id,
            is_compilation=True,
            resolution=series.video_resolution.value,
        )
    finally:
        await export_service.cleanup_compilation(
            inputs.series_id, inputs.compilation_id, context.storage
        )


async def handle_generate_ambience(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Start, poll, or store a clip's generated sound (M31, see `ambience_handler`)."""
    check_not_cancelled(job)
    await run_ambience_job(
        session,
        job,
        video_providers=context.video_providers,
        storage=context.storage,
        animation=context.animation,
        pricing=context.video_pricing,
        reference=context.ambience_reference,
    )


async def handle_restore_ambience(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Join a clip's downloaded segments' sound into its ambience (free, ffmpeg only)."""
    await ambience_service.restore_ambience(session, job, storage=context.storage)


async def handle_import_music(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Check an uploaded track plays and is not too long, then send it to review."""
    await music_service.import_track(
        session,
        job,
        storage=context.storage,
        max_duration_seconds=context.music_max_duration_seconds,
    )


async def handle_generate_music(session: AsyncSession, job: Job, context: JobContext) -> None:
    """Generate an instrumental track (paid with Lyria) and send it to review."""
    await music_service.generate_track(
        session, job, provider=context.music_provider, storage=context.storage
    )


def music_mix(settings: Settings) -> MusicMix:
    return MusicMix(
        bed_level_db=settings.music_bed_level_db,
        duck_db=settings.music_duck_db,
        ramp_ms=settings.music_duck_ramp_ms,
        fade_ms=settings.music_fade_ms,
        loop_crossfade_ms=settings.music_loop_crossfade_ms,
        intro_max_seconds=settings.music_intro_max_seconds,
    )


def ambience_mix(settings: Settings) -> AmbienceMix:
    return AmbienceMix(
        level_db=settings.ambient_level_db,
        duck_db=settings.ambient_duck_db,
        ramp_ms=settings.ambient_duck_ramp_ms,
    )


HANDLERS: dict[JobType, JobHandler] = {
    JobType.generate_script: handle_generate_script,
    JobType.generate_image: handle_generate_image,
    JobType.generate_audio: handle_generate_audio,
    JobType.render_video: handle_render_video,
    JobType.generate_character_design: handle_generate_character_design,
    JobType.generate_line_audio: handle_generate_line_audio,
    JobType.preview_voice: handle_preview_voice,
    JobType.design_voice: handle_design_voice,
    JobType.draft_character: handle_draft_character,
    JobType.rewrite_scene: handle_rewrite_scene,
    JobType.sample_voice: handle_sample_voice,
    JobType.suggest_voices: handle_suggest_voices,
    JobType.generate_clip: handle_generate_clip,
    JobType.make_camera_clip: handle_make_camera_clip,
    JobType.trim_clip: handle_trim_clip,
    JobType.import_clip: handle_import_clip,
    JobType.render_short: handle_render_short,
    JobType.write_publish_kit: handle_write_publish_kit,
    JobType.dub_project: handle_dub_project,
    JobType.generate_thumbnail: handle_generate_thumbnail,
    JobType.generate_motion_prompts: handle_generate_motion_prompts,
    JobType.detect_character_regions: handle_detect_character_regions,
    JobType.review_scene_image: handle_review_scene_image,
    JobType.review_audio: handle_review_audio,
    JobType.review_clip: handle_review_clip,
    JobType.describe_character_photos: handle_describe_character_photos,
    JobType.describe_character_design: handle_describe_character_design,
    JobType.import_character_photo: handle_import_character_photo,
    JobType.export_series_zip: handle_export_series_zip,
    JobType.render_compilation: handle_render_compilation,
    JobType.restore_ambience: handle_restore_ambience,
    JobType.generate_ambience: handle_generate_ambience,
    JobType.import_music: handle_import_music,
    JobType.generate_music: handle_generate_music,
}
