"""Run the whole pipeline without the UI: topic -> script -> images -> audio -> MP4.

Every stage is auto-approved, but everything goes through the real services, database,
and state machine. Run from backend/ (after `docker compose up -d db` and
`uv run alembic upgrade head`):
  uv run python -m scripts.run_pipeline "How volcanoes work"
  uv run python -m scripts.run_pipeline "Bakı" --language az-AZ --aspect-ratio 9:16 --subtitles
  uv run python -m scripts.run_pipeline "Mars" --voice Puck \
      --narration-style "calm documentary narrator"
  uv run python -m scripts.run_pipeline "A robot learns to cook" --series --subtitles
--series creates a series with two characters (Mira and Bolt), generates and approves each
character's main design and turnaround, then makes an episode with both in the cast
(--voice is the narrator's voice). Text and image providers follow TEXT_PROVIDER /
IMAGE_PROVIDER, the voiceover TTS_PROVIDER, and the clips VIDEO_PROVIDER (all placeholder
by default: free and offline; VIDEO_PROVIDER=runpod_wan makes paid Wan clips). Voices are
Gemini voice IDs (--voice, default GEMINI_DEFAULT_NARRATOR_VOICE).
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.base import FIRST_ADMIN_ID
from app.db.enums import TURNAROUND_VIEWS, CharacterView, ContentStatus, JobStatus, TtsProviderName
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.user import User
from app.db.session import get_engine, get_sessionmaker
from app.errors import AppError, JobWait
from app.logging_config import configure_logging
from app.media.loudness import LoudnessTargets
from app.providers.base import ImageProvider, TextProvider, VideoProvider
from app.providers.factory import (
    create_image_provider,
    create_object_storage,
    create_text_provider,
    create_video_provider,
)
from app.providers.placeholder_video import PlaceholderVideoProvider
from app.services import (
    animation_service,
    character_service,
    episode_service,
    project_service,
    render_service,
    script_service,
    series_service,
    storyboard_service,
    voiceover_service,
)
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.auth_service import normalize_email
from app.services.job_service import mark_job_succeeded
from app.services.project_loading import get_project, get_series_scope
from app.services.render_service import DialogueGaps
from app.services.script_service import MAX_SCENES_PER_PROJECT, MIN_SCENES_PER_PROJECT
from app.services.spending import CostEstimator
from app.services.state_machine import advance_stage, set_job_status
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.workers.handlers import ambience_mix
from app.workers.video_handler import run_clip_job

Report = Callable[[str], None]


class PipelineError(Exception):
    """A stage produced failed assets; the message names them."""


type PipelineAsset = (
    ImageAsset | AudioAsset | RenderAsset | CharacterDesignAsset | LineAudioAsset | VideoClipAsset
)
# The characters --series creates: name, personality, look.
SERIES_CHARACTERS = (
    (
        "Mira",
        "Curious and cheerful; asks a lot of questions.",
        "A young girl with curly red hair, round glasses, a yellow raincoat, and blue boots.",
    ),
    (
        "Bolt",
        "A calm, friendly robot who likes to explain things.",
        "A small round silver robot with big blue eyes, short antennae, and orange feet.",
    ),
)


def _require_generated(assets: Sequence[PipelineAsset], what: str) -> None:
    failed = [asset for asset in assets if asset.status is not ContentStatus.pending_approval]
    if failed:
        reasons = "; ".join(f"v{asset.version}: {asset.error_message}" for asset in failed)
        raise PipelineError(f"{len(failed)} {what} failed: {reasons}")


async def run_pipeline(
    session: AsyncSession,
    project: Project,
    *,
    text_provider: TextProvider,
    image_provider: ImageProvider,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    image_concurrency: int,
    max_scenes: int | None = None,
    burn_subtitles: bool = False,
    max_character_references: int = storyboard_service.DEFAULT_MAX_CHARACTER_REFERENCES,
    gaps: DialogueGaps | None = None,
    report: Report = print,
    video_provider: VideoProvider | None = None,
    animation: AnimationSettings | None = None,
) -> Path:
    """Run all five stages with auto-approval and return the final MP4 path (an episode:
    its cast must be ready). The video provider defaults to the free placeholder."""
    video_provider = video_provider or PlaceholderVideoProvider()
    animation = animation or AnimationSettings()
    if project.is_cartoon:
        return await run_episode_pipeline(
            session,
            project,
            text_provider=text_provider,
            image_provider=image_provider,
            tts_providers=tts_providers,
            storage=storage,
            image_concurrency=image_concurrency,
            max_scenes=max_scenes,
            burn_subtitles=burn_subtitles,
            max_character_references=max_character_references,
            gaps=gaps,
            report=report,
            video_provider=video_provider,
            animation=animation,
        )
    report("[1/5] Script: generating...")
    scenes = await script_service.generate_script(
        session, project, text_provider=text_provider, max_scenes=max_scenes
    )
    script_service.approve_all_scripts(project)
    advance_stage(project)
    await session.commit()
    report(f"[1/5] Script: {len(scenes)} scenes approved")

    report("[2/5] Storyboard: generating scene 1 (reference image)...")
    first_images = await storyboard_service.generate_images(
        session,
        project,
        scenes[:1],
        image_provider=image_provider,
        storage=storage,
        concurrency=image_concurrency,
    )
    _require_generated(first_images, "images")
    storyboard_service.approve_image(project, scenes[0])
    await session.commit()
    report(f"[2/5] Storyboard: generating scenes 2-{len(scenes)}...")
    other_images = await storyboard_service.generate_images(
        session,
        project,
        scenes[1:],
        image_provider=image_provider,
        storage=storage,
        concurrency=image_concurrency,
    )
    _require_generated(other_images, "images")
    for scene in scenes[1:]:
        storyboard_service.approve_image(project, scene)
    advance_stage(project)
    await session.commit()
    report(f"[2/5] Storyboard: {len(scenes)} images approved")

    report("[3/5] Voiceover: generating...")
    audio_assets = await voiceover_service.generate_audio(
        session, project, scenes, tts_providers=tts_providers, storage=storage
    )
    _require_generated(audio_assets, "audio files")
    for scene in scenes:
        voiceover_service.approve_audio(project, scene)
    advance_stage(project)
    await session.commit()
    total_ms = sum(asset.duration_ms or 0 for asset in audio_assets)
    report(f"[3/5] Voiceover: {len(scenes)} audio files approved ({total_ms / 1000:.1f}s)")

    await animate_project(
        session,
        project,
        text_provider=text_provider,
        video_provider=video_provider,
        storage=storage,
        gaps=gaps,
        animation=animation,
        report=report,
        step="[4/5]",
    )

    report("[5/5] Render: rendering video...")
    settings = get_settings()
    render = await render_service.render_project(
        session,
        project,
        storage=storage,
        burn_subtitles=burn_subtitles,
        gaps=gaps,
        ambience=ambience_mix(settings),
        loudness=LoudnessTargets(
            integrated_lufs=settings.loudness_target_lufs,
            true_peak_dbtp=settings.loudness_true_peak_dbtp,
            loudness_range_lu=settings.loudness_range_lu,
        ),
    )
    _require_generated([render], "renders")
    render_service.approve_render(project)
    await session.commit()
    assert render.file_path is not None  # noqa: S101 - set by a successful render
    duration_seconds = (render.duration_ms or 0) / 1000
    report(f"[5/5] Render: approved ({duration_seconds:.1f}s), project {project.stage}")
    return storage.resolve(render.file_path)


async def animate_project(
    session: AsyncSession,
    project: Project,
    *,
    text_provider: TextProvider,
    video_provider: VideoProvider,
    storage: LocalStorage,
    gaps: DialogueGaps | None,
    animation: AnimationSettings,
    report: Report,
    step: str,
) -> None:
    """Motion prompts from the approved images, then one clip per scene, all approved. The
    jobs are claimed here (never by a running server) and finished in this process. AI
    clips are made by `video_provider`."""
    context = ClipContext(
        video_providers=VideoProviders.only(video_provider),
        estimator=CostEstimator.free(),
        animation=animation,
        gaps=gaps or DialogueGaps(),
    )
    report(f"{step} Animation: writing motion prompts...")
    locked = await get_project(session, project.id, for_update=True)
    prompts_job = await animation_service.queue_motion_prompts(
        session, locked, include_existing=False, estimator=context.estimator
    )
    await _claim(session, prompts_job)
    await animation_service.write_motion_prompts(
        session, prompts_job, text_provider=text_provider, storage=storage, context=context
    )
    mark_job_succeeded(prompts_job)
    await session.commit()

    locked = await get_project(session, project.id, for_update=True)
    estimates = animation_service.estimate_project(locked, context, scope="missing")
    total = sum((item.cost_usd for item in estimates), Decimal(0))
    report(f"{step} Animation: generating {len(estimates)} clips (about ${total:.2f})...")
    jobs = await animation_service.queue_clips(
        session, locked, context, include_existing=False, expected_cost_usd=total
    )
    for job in jobs:
        await _claim(session, job)
        while True:
            try:
                await run_clip_job(
                    session,
                    job.id,
                    job.target_id or uuid.uuid4(),
                    video_providers=context.video_providers,
                    storage=storage,
                    animation=animation,
                    pricing=context.estimator.video_pricing,
                )
                break
            except JobWait as wait:
                await asyncio.sleep(wait.delay_seconds)
        mark_job_succeeded(job)
        await session.commit()
    locked = await get_project(session, project.id, for_update=True)
    clips = [scene.current_clip for scene in locked.scenes if scene.current_clip is not None]
    _require_generated(clips, "clips")
    for scene in locked.scenes:
        animation_service.approve_clip(locked, scene)
    advance_stage(locked)
    await session.commit()
    project.stage = locked.stage
    report(f"{step} Animation: {len(clips)} clips approved")


async def _claim(session: AsyncSession, job: Job) -> None:
    set_job_status(job, JobStatus.running)
    await session.commit()


async def prepare_series_characters(
    session: AsyncSession,
    series: Series,
    *,
    image_provider: ImageProvider,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    report: Report = print,
) -> list[uuid.UUID]:
    """Add `SERIES_CHARACTERS`, generate and approve each main design, then its turnaround;
    returns the character ids (all ready)."""
    character_ids: list[uuid.UUID] = []
    for name, personality, visual_description in SERIES_CHARACTERS:
        _, character = await character_service.add_character(
            session,
            series.id,
            name=name,
            personality=personality,
            visual_description=visual_description,
            voice_name=None,
            voice_style="",
            tts_providers=tts_providers,
        )
        character_ids.append(character.id)
        for views in ([CharacterView.main], list(TURNAROUND_VIEWS)):
            scope = await get_series_scope(session, series.id, for_update=True)
            character = next(item for item in scope.series.characters if item.id == character.id)
            designs = await character_service.generate_designs(
                session, scope, character, views, image_provider=image_provider, storage=storage
            )
            _require_generated(designs, f"{name} design views")
            for view in views:
                character_service.approve_design_view(scope, character, view)
            await session.commit()
        report(f"[characters] {name}: main design and turnaround approved ({character.voice_name})")
    return character_ids


async def run_episode_pipeline(
    session: AsyncSession,
    project: Project,
    *,
    text_provider: TextProvider,
    image_provider: ImageProvider,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    image_concurrency: int,
    max_scenes: int | None,
    burn_subtitles: bool,
    max_character_references: int,
    gaps: DialogueGaps | None,
    report: Report,
    video_provider: VideoProvider,
    animation: AnimationSettings,
) -> Path:
    """Script -> storyboard -> dialogue audio -> animation -> render for an episode,
    auto-approved."""
    report("[1/5] Script: generating...")
    scenes = await script_service.generate_script(
        session, project, text_provider=text_provider, max_scenes=max_scenes
    )
    script_service.approve_all_scripts(project)
    advance_stage(project)
    await session.commit()
    line_count = sum(len(scene.lines) for scene in scenes)
    report(
        f"[1/5] Script: {len(project.cast)} cast members, {len(scenes)} scenes, "
        f"{line_count} lines approved"
    )

    report("[2/5] Storyboard: generating...")
    images = await storyboard_service.generate_images(
        session,
        project,
        scenes,
        image_provider=image_provider,
        storage=storage,
        concurrency=image_concurrency,
        max_character_references=max_character_references,
    )
    _require_generated(images, "images")
    for scene in scenes:
        storyboard_service.approve_image(project, scene)
    advance_stage(project)
    await session.commit()
    report(f"[2/5] Storyboard: {len(scenes)} images approved")

    report("[3/5] Voiceover: generating line audio...")
    line_audio = await voiceover_service.generate_line_audio(
        session, project, tts_providers=tts_providers, storage=storage
    )
    _require_generated(line_audio, "line audio files")
    for scene in scenes:
        for line in scene.lines:
            voiceover_service.approve_line_audio(project, line)
    advance_stage(project)
    await session.commit()
    report(f"[3/5] Voiceover: {len(line_audio)} line audio files approved")

    await animate_project(
        session,
        project,
        text_provider=text_provider,
        video_provider=video_provider,
        storage=storage,
        gaps=gaps,
        animation=animation,
        report=report,
        step="[4/5]",
    )

    report("[5/5] Render: rendering video...")
    settings = get_settings()
    render = await render_service.render_project(
        session,
        project,
        storage=storage,
        burn_subtitles=burn_subtitles,
        gaps=gaps,
        ambience=ambience_mix(settings),
        loudness=LoudnessTargets(
            integrated_lufs=settings.loudness_target_lufs,
            true_peak_dbtp=settings.loudness_true_peak_dbtp,
            loudness_range_lu=settings.loudness_range_lu,
        ),
    )
    _require_generated([render], "renders")
    render_service.approve_render(project)
    await session.commit()
    assert render.file_path is not None  # noqa: S101 - set by a successful render
    duration_seconds = (render.duration_ms or 0) / 1000
    report(f"[5/5] Render: approved ({duration_seconds:.1f}s), episode {project.stage}")
    return storage.resolve(render.file_path)


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("topic")
    parser.add_argument("--language", default="en-US", help="BCP 47 narration language")
    parser.add_argument(
        "--series",
        action="store_true",
        help="make a series with two characters and render an episode of it",
    )
    parser.add_argument("--voice", help="a Gemini voice ID; default: GEMINI_DEFAULT_NARRATOR_VOICE")
    parser.add_argument(
        "--narration-style", default="", help="voice delivery instruction (Gemini TTS only)"
    )
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default="16:9")
    parser.add_argument("--duration", type=int, default=30, help="target duration in seconds")
    parser.add_argument("--style", default="", help="visual style applied to every image")
    parser.add_argument(
        "--max-scenes",
        type=int,
        choices=range(MIN_SCENES_PER_PROJECT, MAX_SCENES_PER_PROJECT + 1),
        metavar=f"{{{MIN_SCENES_PER_PROJECT}..{MAX_SCENES_PER_PROJECT}}}",
    )
    parser.add_argument("--subtitles", action="store_true", help="burn in subtitles")
    parser.add_argument("--verbose", action="store_true", help="show LOG_LEVEL logs")
    parser.add_argument(
        "--owner-email",
        help="the user who owns what the pipeline makes; default: the first admin",
    )
    arguments = parser.parse_args(argv)
    if arguments.duration <= 0:
        parser.error("--duration must be positive")
    return arguments


async def _create_episode(
    session: AsyncSession,
    arguments: argparse.Namespace,
    *,
    provider_name: TtsProviderName,
    voice: str,
    image_provider: ImageProvider,
    tts_providers: TtsProviders,
    storage: LocalStorage,
    owner_id: uuid.UUID,
) -> Project:
    """A series from the arguments, its two characters made ready, and an episode."""
    series = await series_service.create_series(
        session,
        owner_id=owner_id,
        title=arguments.topic,
        world_description="",
        tone="",
        target_audience="",
        language=arguments.language,
        aspect_ratio=arguments.aspect_ratio,
        style_prompt=arguments.style,
        tts_provider=provider_name,
        voice_name=voice,
        narration_style=arguments.narration_style,
        target_episode_duration_seconds=arguments.duration,
        is_subtitles_enabled=arguments.subtitles,
        tts_providers=tts_providers,
    )
    print(f"Series {series.id}")
    character_ids = await prepare_series_characters(
        session,
        series,
        image_provider=image_provider,
        tts_providers=tts_providers,
        storage=storage,
    )
    episode = await episode_service.create_episode(
        session,
        series.id,
        title=arguments.topic,
        topic=arguments.topic,
        character_ids=character_ids,
        target_duration_seconds=None,
        is_subtitles_enabled=None,
        tts_providers=tts_providers,
    )
    return await get_project(session, episode.id)


async def _owner_id(session: AsyncSession, email: str | None) -> uuid.UUID:
    """The user the CLI works for: `--owner-email`, or the first admin."""
    if email is None:
        return FIRST_ADMIN_ID
    user_id = await session.scalar(select(User.id).where(User.email == normalize_email(email)))
    if user_id is None:
        raise PipelineError(f"No user with the email {email}.")
    return user_id


async def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse_arguments(argv)
    settings = get_settings()
    configure_logging(settings.log_level if arguments.verbose else "WARNING")

    tts_providers = TtsProviders.from_settings(settings, settings.gemini_api_key)
    provider_name = TtsProviderName.gemini
    try:
        voice = arguments.voice or settings.gemini_default_narrator_voice
        tts_providers.check_voice(provider_name, voice)
        async with get_sessionmaker()() as session:
            storage = LocalStorage(settings.storage_root)
            image_provider = create_image_provider(settings, settings.gemini_api_key)
            owner_id = await _owner_id(session, arguments.owner_email)
            if arguments.series:
                project = await _create_episode(
                    session,
                    arguments,
                    provider_name=provider_name,
                    voice=voice,
                    image_provider=image_provider,
                    tts_providers=tts_providers,
                    storage=storage,
                    owner_id=owner_id,
                )
            else:
                created = await project_service.create_project(
                    session,
                    title=arguments.topic,
                    topic=arguments.topic,
                    language=arguments.language,
                    voice_name=voice,
                    tts_provider=provider_name,
                    narration_style=arguments.narration_style,
                    aspect_ratio=arguments.aspect_ratio,
                    target_duration_seconds=arguments.duration,
                    style_prompt=arguments.style,
                    tts_providers=tts_providers,
                    video_resolution=settings.default_video_resolution,
                    owner_id=owner_id,
                )
                project = await get_project(session, created.id)
            print(f"Project {project.id} ({provider_name} voice {voice})")
            video_path = await run_pipeline(
                session,
                project,
                text_provider=create_text_provider(settings, settings.gemini_api_key),
                image_provider=image_provider,
                tts_providers=tts_providers,
                storage=storage,
                image_concurrency=settings.image_concurrency,
                max_scenes=arguments.max_scenes,
                burn_subtitles=arguments.subtitles,
                max_character_references=settings.image_max_character_references,
                gaps=DialogueGaps(
                    same_speaker_ms=settings.dialogue_line_gap_ms,
                    speaker_change_ms=settings.dialogue_speaker_change_gap_ms,
                ),
                video_provider=create_video_provider(
                    settings, storage=create_object_storage(settings)
                ),
                animation=AnimationSettings.from_settings(settings),
            )
    except (AppError, PipelineError) as error:
        print(f"Pipeline failed: {error}", file=sys.stderr)
        return 1
    finally:
        await get_engine().dispose()

    print(f"Done: {video_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
