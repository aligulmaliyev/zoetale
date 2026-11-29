import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, VideoResolution
from app.db.models.asset import RenderAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.user import User
from app.errors import AppError, InvalidTransitionError, NotFoundError
from app.logging_config import current_job_id, log_context
from app.media.ambience import (
    AmbienceMix,
    SpeechInterval,
    ambience_volume_expression,
    dialogue_speech_intervals,
    narration_speech_intervals,
)
from app.media.captions import CaptionStyle, build_highlight_ass
from app.media.dialogue import DialogueSegment, dialogue_duration_ms, dialogue_segments
from app.media.end_card import END_CARD_FILE_NAME, make_end_card
from app.media.ffmpeg import (
    RENDER_FPS,
    VIDEO_SIZES_PX,
    FfmpegProgress,
    build_concat_list,
    build_concat_loudness_arguments,
    build_dialogue_audio_arguments,
    build_final_render_arguments,
    build_scene_from_clip_arguments,
    clip_frame_count,
    has_ffmpeg_filter,
    run_ffmpeg,
    run_ffmpeg_with_progress,
)
from app.media.loudness import (
    LoudnessTargets,
    measure_filter,
    measure_loudness,
    normalize_filter,
)
from app.media.music import MusicBed, MusicCard, MusicPlan, build_music_bed_arguments
from app.media.probe import probe_duration_ms
from app.media.subtitles import (
    TimedWord,
    label_srt,
    merge_srt,
    parse_srt,
    shift_words,
    words_from_json,
)
from app.media.title_cards import draw_title_card
from app.services.ambience_service import is_ambience_heard
from app.services.asset_versions import (
    list_versions,
    mark_failed,
    restore_version,
    start_new_version,
)
from app.services.entitlements import DefaultLimits, entitlements, owner_has_end_card
from app.services.job_service import create_job
from app.services.project_loading import get_project
from app.services.project_settings import effective_settings
from app.services.state_machine import (
    Invalidation,
    advance_stage,
    check_scenes_can_change,
    check_stage_reached,
    earliest_incomplete_stage,
    is_audio_driven,
    set_asset_status,
    stage_index,
)
from app.storage.local import LocalStorage, render_path, render_subtitle_path

logger = logging.getLogger(__name__)

CLIP_TIMEOUT_SECONDS = 300.0
DIALOGUE_AUDIO_TIMEOUT_SECONDS = 120.0
FINAL_RENDER_TIMEOUT_SECONDS = 1800.0
MUSIC_BED_TIMEOUT_SECONDS = 300.0
BED_FILE_NAME = "music-bed.wav"
SUBTITLE_FILE_NAME = "subtitles.srt"
# Word-by-word captions burned in instead of the plain SRT (caption style "highlight").
CAPTIONS_FILE_NAME = "captions.ass"
# Where each scene sits in the finished video (read back by `save_render`, used by Shorts).
TIMELINE_FILE_NAME = "timeline.json"
CONCAT_LIST_FILE_NAME = "clips.txt"
OUTPUT_FILE_NAME = "output.mp4"
# Share of the render progress bar for joining clips when the video is only stream-copied.
COPY_STEP_WEIGHT = 0.05
# The last percent is reported by the job, once the render is saved.
MAX_RUNNING_PERCENT = 99

ProgressReporter = Callable[[int], Awaitable[None]]


@dataclass(frozen=True)
class DialogueGaps:
    """Silence between dialogue lines (DIALOGUE_LINE_GAP_MS, DIALOGUE_SPEAKER_CHANGE_GAP_MS)."""

    same_speaker_ms: int = 350
    speaker_change_ms: int = 550


@dataclass(frozen=True)
class LineMedia:
    """One approved dialogue line: its audio and subtitles, and where it sits in the scene."""

    audio_path: str
    subtitle_path: str | None
    speaker_name: str | None
    segment: DialogueSegment
    # M28: real word timings of the line (ElevenLabs), for highlight captions.
    words_path: str | None = None


@dataclass(frozen=True)
class SceneMedia:
    """A scene's approved clip and audio. A cartoon scene has no audio file of its own:
    `audio_path` is None and its `lines` are assembled at render time; the duration then
    includes the gaps between lines."""

    clip_path: str
    clip_duration_ms: int
    audio_path: str | None
    audio_duration_ms: int
    subtitle_path: str | None
    lines: tuple[LineMedia, ...] = ()
    # The clip's ambience when the scene keeps it (None: dropped, or the clip has none).
    ambience_path: str | None = None
    # When someone speaks (scene time): where the ambience is ducked.
    speech_intervals: tuple[SpeechInterval, ...] = ()
    # A lip-sync clip (M25) plays at 1.0x: its lips follow the speech.
    is_speed_fixed: bool = False
    # M28: real word timings of a narration scene's audio (ElevenLabs).
    words_path: str | None = None


class RenderProgress:
    """Overall render percent from per-step ffmpeg progress (pure).

    Work is counted in frames: each scene clip is encoded frame by frame, and so is the
    final join when subtitles are burned in; a stream-copied join is quick and gets only
    `COPY_STEP_WEIGHT` of the clip work.
    """

    def __init__(self, clip_frame_counts: list[int], *, is_final_reencoded: bool) -> None:
        self._clip_frame_counts = clip_frame_counts
        self._clip_frames_total = sum(clip_frame_counts)
        self._final_units = (
            self._clip_frames_total
            if is_final_reencoded
            else max(1, round(self._clip_frames_total * COPY_STEP_WEIGHT))
        )
        self._total_units = self._clip_frames_total + self._final_units

    def clip_percent(self, clip_index: int, frames_done: int) -> int:
        """Percent while scene clip `clip_index` has encoded `frames_done` frames."""
        frames_before = sum(self._clip_frame_counts[:clip_index])
        frames_in_clip = min(max(frames_done, 0), self._clip_frame_counts[clip_index])
        return self._percent(frames_before + frames_in_clip)

    def final_percent(self, out_time_ms: int) -> int:
        """Percent while the final join has written `out_time_ms` of video."""
        frames_done = out_time_ms * RENDER_FPS / 1000
        share = min(max(frames_done / max(self._clip_frames_total, 1), 0.0), 1.0)
        return self._percent(self._clip_frames_total + share * self._final_units)

    def _percent(self, units_done: float) -> int:
        return min(MAX_RUNNING_PERCENT, int(100 * units_done / self._total_units))


def collect_scene_media(project: Project, *, gaps: DialogueGaps | None = None) -> list[SceneMedia]:
    """The approved current clip and audio (cartoon: line audio) of every scene, in order.

    Raises InvalidTransitionError unless every gate up to the animation is met.
    """
    if stage_index(project, earliest_incomplete_stage(project)) < stage_index(
        project, ProjectStage.render
    ):
        raise InvalidTransitionError(
            "Every scene needs an approved image, audio, and clip before rendering.",
            details={"project_id": str(project.id)},
        )
    if project.is_cartoon:
        return [
            _cartoon_scene_media(project, scene, gaps or DialogueGaps()) for scene in project.scenes
        ]
    media: list[SceneMedia] = []
    # Narration scenes speak from their start to the end of their voiceover.
    for scene in project.scenes:
        clip_file, clip_ms = _clip_of(scene)
        audio = scene.current_audio
        if audio is None or audio.file_path is None or audio.duration_ms is None:
            raise NotFoundError("A scene is missing its media files.", {"scene_id": str(scene.id)})
        media.append(
            SceneMedia(
                clip_path=clip_file,
                clip_duration_ms=clip_ms,
                audio_path=audio.file_path,
                audio_duration_ms=audio.duration_ms,
                subtitle_path=audio.subtitle_path,
                words_path=audio.words_path,
                ambience_path=_ambience_of(project, scene),
                speech_intervals=tuple(narration_speech_intervals(audio.duration_ms)),
                is_speed_fixed=is_audio_driven(scene.current_clip),
            )
        )
    return media


def _ambience_of(project: Project, scene: Scene) -> str | None:
    clip = scene.current_clip
    return clip.ambience_path if clip is not None and is_ambience_heard(project, scene) else None


def _clip_of(scene: Scene) -> tuple[str, int]:
    clip = scene.current_clip
    if clip is None or clip.file_path is None or not clip.duration_ms:
        raise NotFoundError("A scene is missing its clip.", {"scene_id": str(scene.id)})
    return clip.file_path, clip.duration_ms


def _cartoon_scene_media(project: Project, scene: Scene, gaps: DialogueGaps) -> SceneMedia:
    clip_file, clip_ms = _clip_of(scene)
    audio_assets = [line.current_audio for line in scene.lines]
    if not scene.lines:
        raise NotFoundError("A scene is missing its media files.", {"scene_id": str(scene.id)})
    files: list[tuple[str, int, str | None]] = []
    words_paths: list[str | None] = []
    for audio in audio_assets:
        if audio is None or audio.file_path is None or audio.duration_ms is None:
            raise NotFoundError("A line is missing its audio.", {"scene_id": str(scene.id)})
        files.append((audio.file_path, audio.duration_ms, audio.subtitle_path))
        words_paths.append(audio.words_path)
    segments = dialogue_segments(
        [line.character_id for line in scene.lines],
        [duration_ms for _, duration_ms, _ in files],
        same_speaker_gap_ms=gaps.same_speaker_ms,
        speaker_change_gap_ms=gaps.speaker_change_ms,
    )
    names = {character.id: character.name for character in project.cast}
    lines = tuple(
        LineMedia(
            audio_path=audio_path,
            subtitle_path=line_subtitle_path,
            speaker_name=names.get(line.character_id) if line.character_id else None,
            segment=segment,
            words_path=words_path,
        )
        for line, (audio_path, _, line_subtitle_path), segment, words_path in zip(
            scene.lines, files, segments, words_paths, strict=True
        )
    )
    return SceneMedia(
        clip_path=clip_file,
        clip_duration_ms=clip_ms,
        audio_path=None,
        audio_duration_ms=dialogue_duration_ms(segments),
        subtitle_path=None,
        lines=lines,
        ambience_path=_ambience_of(project, scene),
        speech_intervals=tuple(dialogue_speech_intervals(segments)),
        is_speed_fixed=is_audio_driven(scene.current_clip),
    )


async def start_render(session: AsyncSession, project: Project) -> RenderAsset:
    """Create a `generating` render version; does not commit.

    Raises InvalidTransitionError unless every scene has an approved image and audio.
    """
    collect_scene_media(project)
    return await start_new_version(session, project, project, RenderAsset())


async def queue_render(
    session: AsyncSession,
    project: Project,
    *,
    burn_subtitles: bool | None,
    caption_style: CaptionStyle = "plain",
) -> Job:
    """Queue a `render_video` job; commits. `project` must be locked.

    `burn_subtitles` None means the project's default (an episode: its series' or its own
    `is_subtitles_enabled`; a narration project: off).
    """
    check_stage_reached(project, ProjectStage.render)
    if burn_subtitles is None:
        burn_subtitles = effective_settings(project).is_subtitles_enabled
    render = await start_render(session, project)
    # M45: decided now, kept on the version: a later plan change never touches it.
    render.has_end_card = await owner_has_end_card(session, project.owner_id)
    job = create_job(
        session,
        project,
        JobType.render_video,
        target_id=render.id,
        payload={
            "version": render.version,
            "burn_subtitles": burn_subtitles,
            "caption_style": caption_style,
            # M42 A5: the owner's plan caps the render's size, decided now.
            "max_resolution": await max_render_resolution(session, project.owner_id),
        },
    )
    await session.commit()
    return job


async def max_render_resolution(session: AsyncSession, owner_id: uuid.UUID) -> str:
    owner = await session.get(User, owner_id)
    if owner is None:
        return VideoResolution.p1080.value
    return (await entitlements(session, owner, DefaultLimits())).max_render_resolution


def render_resolution(wanted: VideoResolution, max_resolution: str | None) -> VideoResolution:
    """The render's resolution: the project's, at most the plan's (pure)."""
    if max_resolution == VideoResolution.p720.value:
        return VideoResolution.p720
    return wanted


async def produce_render(
    project: Project,
    *,
    storage: LocalStorage,
    burn_subtitles: bool,
    on_progress: ProgressReporter | None = None,
    gaps: DialogueGaps | None = None,
    loudness: LoudnessTargets | None = None,
    ambience: AmbienceMix | None = None,
    music: MusicPlan | None = None,
    caption_style: CaptionStyle = "plain",
    max_resolution: str | None = None,
    has_end_card: bool = False,
) -> Path:
    """Render the approved scenes into the project's `tmp/` and return the MP4 path; kept
    ambience is mixed under the speech (`ambience`), an episode's music plays as planned
    (`music`: intro, bed, outro; `music_service.render_music_plan`), and the final mix is
    normalized to `loudness` (two passes). M45: with `has_end_card` the Zoetale end card
    follows the last part (the outro, or the last scene) and the mix fades out before it.

    Touches no database state; `on_progress` gets the overall percent (0-99) as ffmpeg
    works, unthrottled. Call `cleanup_render` afterwards, whatever happens.
    """
    scene_media = collect_scene_media(project, gaps=gaps)
    tmp_dir = await storage.reset_workspace(_workspace_name(project))
    with log_context(project_id=str(project.id)):
        return await _render_to_tmp(
            project,
            scene_media,
            storage,
            tmp_dir,
            burn_subtitles,
            on_progress,
            loudness or LoudnessTargets(),
            ambience or AmbienceMix(),
            music,
            caption_style,
            max_resolution,
            has_end_card,
        )


async def save_render(
    project: Project,
    render: RenderAsset,
    output: Path,
    storage: LocalStorage,
    music: MusicPlan | None = None,
) -> None:
    """Publish the finished MP4 and its merged SRT (removing a crashed attempt's
    leftovers), measure it, and move to `pending_approval`."""
    relative_path = render_path(project.id, render.version)
    subtitles = output.with_name(SUBTITLE_FILE_NAME)
    relative_subtitle_path = render_subtitle_path(project.id, render.version)
    if render.file_path is None:
        await storage.remove_orphan_file(relative_path)
        await storage.remove_orphan_file(relative_subtitle_path)
    if await asyncio.to_thread(subtitles.is_file):
        await storage.move_into_place(subtitles, relative_subtitle_path)
        render.subtitle_path = relative_subtitle_path
    duration_ms = await probe_duration_ms(output)
    await storage.move_into_place(output, relative_path)
    render.file_path = relative_path
    render.duration_ms = duration_ms
    render.music_snapshot = music.snapshot if music is not None else []
    timeline = output.with_name(TIMELINE_FILE_NAME)
    if await asyncio.to_thread(timeline.is_file):
        render.scene_timeline = json.loads(await asyncio.to_thread(timeline.read_text, "utf-8"))
    set_asset_status(project, render, ContentStatus.pending_approval)


def _workspace_name(project: Project) -> str:
    """M49: the render's work dir, `tmp/jobs/{job_id}/` (the CLI: `render-{project_id}`)."""
    return current_job_id() or f"render-{project.id}"


async def cleanup_render(project: Project, storage: LocalStorage) -> None:
    await storage.remove_workspace(_workspace_name(project))


async def render_project(
    session: AsyncSession,
    project: Project,
    *,
    storage: LocalStorage,
    burn_subtitles: bool = False,
    gaps: DialogueGaps | None = None,
    loudness: LoudnessTargets | None = None,
    ambience: AmbienceMix | None = None,
    music: MusicPlan | None = None,
) -> RenderAsset:
    """Render a new video version from the approved scenes (CLI).

    Commits after marking `generating` and at the end. On an ffmpeg or storage error the
    render ends as `failed` with `error_message`. `tmp/` is cleared before and after.
    """
    render = await start_render(session, project)
    await session.commit()

    with log_context(project_id=str(project.id)):
        try:
            output = await produce_render(
                project,
                storage=storage,
                burn_subtitles=burn_subtitles,
                gaps=gaps,
                loudness=loudness,
                ambience=ambience,
                music=music,
            )
            await save_render(project, render, output, storage, music)
        except Exception as error:
            logger.warning("Render failed: %s", error)
            mark_failed(project, render, error)
            await session.commit()
            if not isinstance(error, AppError):
                raise
            return render
        finally:
            await cleanup_render(project, storage)
    await session.commit()
    return render


async def _render_to_tmp(
    project: Project,
    scene_media: list[SceneMedia],
    storage: LocalStorage,
    tmp_dir: Path,
    burn_subtitles: bool,
    on_progress: ProgressReporter | None,
    loudness: LoudnessTargets,
    ambience: AmbienceMix,
    music: MusicPlan | None,
    caption_style: CaptionStyle = "plain",
    max_resolution: str | None = None,
    has_end_card: bool = False,
) -> Path:
    settings = effective_settings(project)
    # The render is made at the clips' resolution (never upscaled), at most the plan's.
    resolution = render_resolution(settings.video_resolution, max_resolution)
    width_px, height_px = VIDEO_SIZES_PX[resolution.value][settings.aspect_ratio]
    if burn_subtitles and not await asyncio.to_thread(has_ffmpeg_filter, "subtitles"):
        logger.warning("ffmpeg has no 'subtitles' filter; rendering without subtitles")
        burn_subtitles = False
    frame_counts = [clip_frame_count(media.audio_duration_ms) for media in scene_media]
    progress = RenderProgress(frame_counts, is_final_reencoded=burn_subtitles)

    async def report(percent: int) -> None:
        if on_progress is not None:
            await on_progress(percent)

    clip_paths: list[Path] = []
    subtitle_parts: list[tuple[str, int]] = []
    # M28: real word timings on the render's timeline (only where the audio has them).
    timed_words: list[TimedWord] = []
    # Everything after the intro is shifted by it (subtitles; the bed starts after it).
    intro_ms = 0
    if music is not None and music.intro is not None:
        clip_paths.append(
            await _music_card(music, music.intro, "intro", storage, tmp_dir, width_px, height_px)
        )
        intro_ms = music.intro.duration_ms
    speech: list[SpeechInterval] = []
    timeline: list[dict[str, str | int]] = []
    total_frames = 0
    for index, media in enumerate(scene_media):
        clip_path = tmp_dir / f"clip-{index:03d}.mkv"
        audio_path = (
            storage.media_input(media.audio_path)
            if media.audio_path is not None
            else await _assemble_dialogue(media, storage, tmp_dir / f"dialogue-{index:03d}.wav")
        )

        async def on_clip_progress(update: FfmpegProgress, index: int = index) -> None:
            if update.frame is not None:
                await report(progress.clip_percent(index, update.frame))

        await run_ffmpeg_with_progress(
            build_scene_from_clip_arguments(
                clip_path=storage.media_input(media.clip_path),
                clip_duration_ms=media.clip_duration_ms,
                audio_path=audio_path,
                output_path=clip_path,
                audio_duration_ms=media.audio_duration_ms,
                width_px=width_px,
                height_px=height_px,
                ambience_path=(
                    storage.media_input(media.ambience_path) if media.ambience_path else None
                ),
                ambience_volume=(
                    ambience_volume_expression(media.speech_intervals, ambience)
                    if media.ambience_path
                    else None
                ),
                is_speed_fixed=media.is_speed_fixed,
            ),
            timeout_seconds=CLIP_TIMEOUT_SECONDS,
            on_progress=on_clip_progress,
        )
        clip_paths.append(clip_path)
        # Always collected: the render keeps its SRT whether or not it is burned in.
        srt = await _scene_subtitles(media, storage)
        scene_start_ms = round(total_frames * 1000 / RENDER_FPS)
        if srt is not None:
            subtitle_parts.append((srt, intro_ms + scene_start_ms))
        timed_words += shift_words(await _scene_words(media, storage), intro_ms + scene_start_ms)
        speech += [
            (start + scene_start_ms, end + scene_start_ms) for start, end in media.speech_intervals
        ]
        total_frames += frame_counts[index]
        timeline.append(
            {
                "scene_id": str(project.scenes[index].id),
                "start_ms": intro_ms + scene_start_ms,
                "end_ms": intro_ms + round(total_frames * 1000 / RENDER_FPS),
            }
        )
    outro_ms = 0
    if music is not None and music.outro is not None:
        clip_paths.append(
            await _music_card(music, music.outro, "outro", storage, tmp_dir, width_px, height_px)
        )
        outro_ms = music.outro.duration_ms
    # M45: the end card starts where everything else ends; the mix fades out before it.
    end_card_at_ms: int | None = None
    if has_end_card:
        clip_paths.append(
            await make_end_card(
                output_path=tmp_dir / END_CARD_FILE_NAME, width_px=width_px, height_px=height_px
            )
        )
        end_card_at_ms = intro_ms + round(total_frames * 1000 / RENDER_FPS) + outro_ms
    bed_path = (
        await _music_bed(
            music,
            music.bed,
            storage,
            tmp_dir / BED_FILE_NAME,
            scenes_ms=round(total_frames * 1000 / RENDER_FPS),
            speech=speech,
        )
        if music is not None and music.bed is not None
        else None
    )

    concat_list_path = tmp_dir / CONCAT_LIST_FILE_NAME
    await asyncio.to_thread(
        concat_list_path.write_text, build_concat_list(clip_paths), encoding="utf-8"
    )

    await asyncio.to_thread(
        (tmp_dir / TIMELINE_FILE_NAME).write_text, json.dumps(timeline), encoding="utf-8"
    )
    subtitle_file_name: str | None = None
    merged_srt = merge_srt(subtitle_parts)
    if merged_srt:
        await asyncio.to_thread(
            (tmp_dir / SUBTITLE_FILE_NAME).write_text, merged_srt, encoding="utf-8"
        )
        if burn_subtitles and caption_style == "highlight":
            captions = build_highlight_ass(
                parse_srt(merged_srt), width_px=width_px, height_px=height_px, timed=timed_words
            )
            await asyncio.to_thread(
                (tmp_dir / CAPTIONS_FILE_NAME).write_text, captions, encoding="utf-8"
            )
            subtitle_file_name = CAPTIONS_FILE_NAME
        elif burn_subtitles:
            subtitle_file_name = SUBTITLE_FILE_NAME

    async def on_final_progress(update: FfmpegProgress) -> None:
        if update.out_time_ms is not None:
            await report(progress.final_percent(update.out_time_ms))

    # Loudness pass 1: the joined scene audio (PCM, quick to read).
    measured = await measure_loudness(
        build_concat_loudness_arguments(
            concat_list_path=concat_list_path,
            measure_filter=measure_filter(loudness),
            bed_path=bed_path,
            bed_delay_ms=intro_ms,
        ),
        timeout_seconds=FINAL_RENDER_TIMEOUT_SECONDS,
    )
    output_path = tmp_dir / OUTPUT_FILE_NAME
    await run_ffmpeg_with_progress(
        build_final_render_arguments(
            concat_list_path=concat_list_path,
            output_path=output_path,
            audio_filter=normalize_filter(loudness, measured),
            subtitle_file_name=subtitle_file_name,
            bed_path=bed_path,
            bed_delay_ms=intro_ms,
            fade_out_end_ms=end_card_at_ms,
        ),
        timeout_seconds=FINAL_RENDER_TIMEOUT_SECONDS,
        on_progress=on_final_progress,
        cwd=tmp_dir,
    )
    return output_path


async def _music_card(
    music: MusicPlan,
    card: MusicCard,
    name: str,
    storage: LocalStorage,
    tmp_dir: Path,
    width_px: int,
    height_px: int,
) -> Path:
    """The intro or outro: a title card with the track as its sound, faded out."""
    return await draw_title_card(
        lines=list(card.lines),
        card_dir=tmp_dir / f"music-{name}",
        width_px=width_px,
        height_px=height_px,
        duration_seconds=card.duration_ms / 1000,
        # A still looped by the image2 demuxer: fetched (`storage/media_access.py`).
        background_path=(
            await storage.fetch_to_tmp(music.background_path, tmp_dir)
            if music.background_path is not None
            else None
        ),
        music_path=storage.media_input(card.path),
        fade_out_ms=music.mix.fade_ms,
    )


async def _music_bed(
    music: MusicPlan,
    bed: MusicBed,
    storage: LocalStorage,
    output_path: Path,
    *,
    scenes_ms: int,
    speech: list[SpeechInterval],
) -> Path:
    """The bed under the scenes: looped with crossfaded seams, faded, ducked under speech."""
    mix = music.mix
    await run_ffmpeg(
        build_music_bed_arguments(
            track_path=storage.media_input(bed.path),
            track_duration_ms=bed.track_duration_ms,
            total_ms=scenes_ms,
            mix=mix,
            volume_expression=ambience_volume_expression(
                speech,
                AmbienceMix(level_db=mix.bed_level_db, duck_db=mix.duck_db, ramp_ms=mix.ramp_ms),
            ),
            output_path=output_path,
        ),
        timeout_seconds=MUSIC_BED_TIMEOUT_SECONDS,
    )
    return output_path


async def build_render_subtitles(
    project: Project, storage: LocalStorage, *, gaps: DialogueGaps | None = None
) -> str | None:
    """The merged SRT a render of the project's current scenes has (None without cues):
    for renders made before their SRT was kept. Timed as `_render_to_tmp` cuts the scenes."""
    parts: list[tuple[str, int]] = []
    total_frames = 0
    for media in collect_scene_media(project, gaps=gaps):
        srt = await _scene_subtitles(media, storage)
        if srt is not None:
            parts.append((srt, round(total_frames * 1000 / RENDER_FPS)))
        total_frames += clip_frame_count(media.audio_duration_ms)
    return merge_srt(parts) or None


async def _assemble_dialogue(media: SceneMedia, storage: LocalStorage, output_path: Path) -> Path:
    """Join an episode scene's line audio (with gaps) into one WAV in `tmp/`."""
    await run_ffmpeg(
        build_dialogue_audio_arguments(
            line_audio_paths=[storage.media_input(line.audio_path) for line in media.lines],
            segment_lengths_ms=[
                (line.segment.duration_ms, line.segment.gap_ms) for line in media.lines
            ],
            output_path=output_path,
        ),
        timeout_seconds=DIALOGUE_AUDIO_TIMEOUT_SECONDS,
    )
    return output_path


async def _scene_subtitles(media: SceneMedia, storage: LocalStorage) -> str | None:
    """The scene's SRT; a cartoon scene's is merged from its lines, each cue prefixed
    with the speaker's name (`Name: `)."""
    if not media.lines:
        if media.subtitle_path is None:
            return None
        return (await storage.read_bytes(media.subtitle_path)).decode("utf-8")
    parts: list[tuple[str, int]] = []
    for line in media.lines:
        if line.subtitle_path is None:
            continue
        srt = (await storage.read_bytes(line.subtitle_path)).decode("utf-8")
        parts.append((label_srt(srt, line.speaker_name), line.segment.offset_ms))
    return merge_srt(parts) if parts else None


async def _read_words(storage: LocalStorage, relative_path: str | None) -> list[TimedWord]:
    if relative_path is None:
        return []
    try:
        return words_from_json((await storage.read_bytes(relative_path)).decode("utf-8"))
    except (OSError, UnicodeDecodeError):
        # Captions then estimate the times, as for audio without word timings.
        logger.warning("Word timings could not be read: %s", relative_path)
        return []


async def _scene_words(media: SceneMedia, storage: LocalStorage) -> list[TimedWord]:
    """The scene's real word timings (scene time); a cartoon scene's from its lines, each
    shifted to where the line starts."""
    if not media.lines:
        return await _read_words(storage, media.words_path)
    words: list[TimedWord] = []
    for line in media.lines:
        words += shift_words(await _read_words(storage, line.words_path), line.segment.offset_ms)
    return words


def approve_render(project: Project) -> None:
    """Approve the current render; a project in the render stage becomes `completed`."""
    render = project.current_render
    if render is None:
        raise NotFoundError("The project has no render.", {"project_id": str(project.id)})
    set_asset_status(project, render, ContentStatus.approved)
    if project.stage is ProjectStage.render:
        advance_stage(project)


async def approve_project_render(session: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await get_project(session, project_id, for_update=True)
    approve_render(project)
    await session.commit()
    return project


# --- M36: version history of renders -----------------------------------------------------


async def list_renders(session: AsyncSession, project_id: uuid.UUID) -> list[RenderAsset]:
    """Every render version of the project, newest first."""
    project = await get_project(session, project_id)
    return await list_versions(session, RenderAsset, project.id)


async def restore_render(
    session: AsyncSession, project_id: uuid.UUID, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older render current again, back in review; commits. The previous one goes
    to draft (a completed project moves back to Render until it is approved). 404 for
    another project's version; 409 before the Render stage and while a render generates
    (and for a completed episode, read-only until reopened)."""
    project = await get_project(session, project_id, for_update=True)
    render = await session.get(RenderAsset, asset_id, populate_existing=True)
    if render is None or render.project_id != project.id:
        raise NotFoundError(
            "Render version not found for this project.",
            {"project_id": str(project_id), "asset_id": str(asset_id)},
        )
    check_stage_reached(project, ProjectStage.render)
    check_scenes_can_change(project)
    invalidations = await restore_version(session, project, project, render)
    await session.commit()
    return invalidations
