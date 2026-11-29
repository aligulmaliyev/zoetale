"""Loudness of what the app renders: mono speech is upmixed without a level loss, and every
episode render and compilation is normalized to the loudness targets (two-pass loudnorm)."""

import shutil
import uuid
from pathlib import Path

import pytest

from app.db.enums import ContentStatus, ProjectStage
from app.media.ffmpeg import build_scene_from_clip_arguments, run_ffmpeg
from app.media.loudness import LoudnessTargets
from app.media.probe import probe_duration_ms
from app.services.export_service import (
    CompilationEpisodeMedia,
    CompilationInputs,
    cleanup_compilation,
    produce_compilation,
)
from app.services.render_service import cleanup_render, produce_render
from app.storage.local import LocalStorage
from tests.factories import add_audio, add_clip, add_image, add_scene, make_project
from tests.integration.loudness_support import channel_peaks_db, measure

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

CS = ContentStatus
TARGETS = LoudnessTargets()
LOUDNESS_TOLERANCE_LU = 1.0
TRUE_PEAK_TOLERANCE_DB = 0.3
# In dynamic mode `loudnorm`'s limiter holds back the bursts and the mix ends a little under
# the target (about 1 LU for these test signals; prod's speech reached -16.0).
DYNAMIC_LOUDNESS_TOLERANCE_LU = 2.0
# The AAC encode of those sharp bursts overshoots the limiter's peak a little (0.4 dB seen).
DYNAMIC_TRUE_PEAK_TOLERANCE_DB = 0.6


async def _write(storage: LocalStorage, relative_path: str, arguments: list[str]) -> Path:
    path = storage.resolve(relative_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        ["-hide_banner", "-loglevel", "error", "-y", *arguments, str(path)], timeout_seconds=60
    )
    return path


def _tone(seconds: float, gain_db: float, frequency_hz: int = 440) -> list[str]:
    """A mono tone, like TTS speech (mono MP3)."""
    return [
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={frequency_hz}:duration={seconds}",
        "-af",
        f"volume={gain_db}dB",
        "-ac",
        "1",
    ]


def _hot_speech(seconds: float, *, is_stereo: bool = False) -> list[str]:
    """Speech-like audio whose peaks sit far above its loudness: a quiet tone, loud bursts.
    One linear gain to the target would push the peaks past the true peak limit, so pass 2's
    `loudnorm` falls back to dynamic mode (prod 1.7: ffmpeg 5.1 then failed to choose the
    encoder's channel layout). Mono like TTS speech, or the same signal on both channels at
    full level (an `-ac 2` upmix would lower the peaks by 3 dB). Peak over loudness: about
    19 dB mono, 16 dB stereo (both channels add 3 dB of loudness; prod's speech: 16 dB in
    the mix); one gain allows 14.5."""
    channels = ["-af", "pan=stereo|c0=c0|c1=c0"] if is_stereo else ["-ac", "1"]
    # Commas inside the expression are escaped for the filtergraph parser.
    bursts = r"0.95*lt(mod(t\,0.25)\,0.004)*sin(2*PI*2000*t)"
    return [
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc=0.04*sin(2*PI*300*t)+{bursts}:s=24000:d={seconds}",
        *channels,
    ]


def _needs_dynamic_mode(
    source_lufs: float, source_peak_dbtp: float, *, upmix_gain_lu: float = 0.0
) -> bool:
    """Whether one linear gain to the target would pass the true peak limit. Mono speech
    upmixed to both channels is `upmix_gain_lu` (3) louder in the mix at the same peak."""
    gain_db = TARGETS.integrated_lufs - (source_lufs + upmix_gain_lu)
    return source_peak_dbtp + gain_db > TARGETS.true_peak_dbtp


def _assert_on_target(
    loudness_lufs: float,
    true_peak_dbtp: float,
    *,
    tolerance_lu: float = LOUDNESS_TOLERANCE_LU,
    peak_tolerance_db: float = TRUE_PEAK_TOLERANCE_DB,
) -> None:
    assert abs(loudness_lufs - TARGETS.integrated_lufs) <= tolerance_lu
    assert true_peak_dbtp <= TARGETS.true_peak_dbtp + peak_tolerance_db


async def test_mono_speech_is_on_both_channels_at_full_level(storage: LocalStorage) -> None:
    voice = await _write(storage, "voice.mp3", _tone(2, -20))
    clip = await _write(
        storage, "clip.mp4", ["-f", "lavfi", "-i", "testsrc=size=128x72:rate=24:duration=3"]
    )
    output = storage.resolve("scene.mkv")
    await run_ffmpeg(
        build_scene_from_clip_arguments(
            clip_path=clip,
            clip_duration_ms=3000,
            audio_path=voice,
            output_path=output,
            audio_duration_ms=await probe_duration_ms(voice),
            width_px=128,
            height_px=72,
        ),
        timeout_seconds=60,
    )

    (source_peak,) = await channel_peaks_db(voice)
    left, right = await channel_peaks_db(output)
    # No -3 dB centre-channel loss: each channel peaks where the mono voice does.
    assert left == pytest.approx(source_peak, abs=0.3)
    assert right == pytest.approx(source_peak, abs=0.3)


async def test_an_episode_render_is_normalized(storage: LocalStorage) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    # A quiet scene and a louder one: the mix, not each scene, is brought to the target.
    for index, gain_db in enumerate((-32, -26)):
        scene = add_scene(project)
        scene.id = uuid.uuid4()
        add_image(scene, CS.approved)
        audio = add_audio(scene, CS.approved)
        clip = add_clip(scene, CS.approved, segment_seconds=[4])
        audio.file_path = f"voice-{index}.mp3"
        voice = await _write(storage, audio.file_path, _tone(3, gain_db, 300 + 200 * index))
        audio.duration_ms = await probe_duration_ms(voice)
        clip.file_path = f"clip-{index}.mp4"
        video = await _write(
            storage, clip.file_path, ["-f", "lavfi", "-i", "testsrc=size=128x72:rate=24:duration=4"]
        )
        clip.duration_ms = await probe_duration_ms(video)
    before = await measure(storage.resolve("voice-1.mp3"))
    assert before.integrated_lufs < TARGETS.integrated_lufs - 5

    output = await produce_render(project, storage=storage, burn_subtitles=False)
    try:
        loudness = await measure(output)
    finally:
        await cleanup_render(project, storage)

    _assert_on_target(loudness.integrated_lufs, loudness.true_peak_dbtp)


async def test_a_render_whose_peaks_force_dynamic_mode_is_normalized(
    storage: LocalStorage,
) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    for index in range(2):
        scene = add_scene(project)
        scene.id = uuid.uuid4()
        add_image(scene, CS.approved)
        audio = add_audio(scene, CS.approved)
        clip = add_clip(scene, CS.approved, segment_seconds=[4])
        audio.file_path = f"hot-voice-{index}.mp3"
        voice = await _write(storage, audio.file_path, _hot_speech(3))
        audio.duration_ms = await probe_duration_ms(voice)
        clip.file_path = f"hot-clip-{index}.mp4"
        video = await _write(
            storage, clip.file_path, ["-f", "lavfi", "-i", "testsrc=size=128x72:rate=24:duration=4"]
        )
        clip.duration_ms = await probe_duration_ms(video)
    source = await measure(storage.resolve("hot-voice-0.mp3"))
    assert _needs_dynamic_mode(source.integrated_lufs, source.true_peak_dbtp, upmix_gain_lu=3)

    output = await produce_render(project, storage=storage, burn_subtitles=False)
    try:
        loudness = await measure(output)
        peaks = await channel_peaks_db(output)
    finally:
        await cleanup_render(project, storage)

    _assert_on_target(
        loudness.integrated_lufs,
        loudness.true_peak_dbtp,
        tolerance_lu=DYNAMIC_LOUDNESS_TOLERANCE_LU,
        peak_tolerance_db=DYNAMIC_TRUE_PEAK_TOLERANCE_DB,
    )
    assert len(peaks) == 2


async def _episode(
    storage: LocalStorage, name: str, gain_db: float, *, is_hot: bool = False
) -> CompilationEpisodeMedia:
    await _write(
        storage,
        name,
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x180:rate=30:duration=3",
            *(_hot_speech(3, is_stereo=True) if is_hot else _tone(3, gain_db)),
            "-ac",
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            # AAC flattens the bursts: a hot episode keeps its PCM (in Matroska).
            "pcm_s16le" if is_hot else "aac",
            "-shortest",
        ],
    )
    return CompilationEpisodeMedia(
        number=1, title=name, render_id=uuid.uuid4(), render_path=name, duration_ms=3000
    )


async def test_a_compilation_is_normalized(storage: LocalStorage) -> None:
    # Episodes rendered before normalization: one too quiet, one too loud.
    inputs = CompilationInputs(
        series_id=uuid.uuid4(),
        compilation_id=uuid.uuid4(),
        language="az-AZ",
        width_px=320,
        height_px=180,
        has_title_cards=True,
        title_card_seconds=1,
        background_path=None,
        episodes=(
            await _episode(storage, "quiet.mp4", -34),
            await _episode(storage, "loud.mp4", -4),
        ),
    )

    output = await produce_compilation(inputs, storage=storage, loudness=TARGETS)
    try:
        loudness = await measure(output)
    finally:
        await cleanup_compilation(inputs.series_id, inputs.compilation_id, storage)

    _assert_on_target(loudness.integrated_lufs, loudness.true_peak_dbtp)


async def test_a_compilation_whose_peaks_force_dynamic_mode_is_normalized(
    storage: LocalStorage,
) -> None:
    inputs = CompilationInputs(
        series_id=uuid.uuid4(),
        compilation_id=uuid.uuid4(),
        language="az-AZ",
        width_px=320,
        height_px=180,
        has_title_cards=False,
        title_card_seconds=1,
        background_path=None,
        episodes=(
            await _episode(storage, "hot-a.mkv", 0, is_hot=True),
            await _episode(storage, "hot-b.mkv", 0, is_hot=True),
        ),
    )
    source = await measure(storage.resolve("hot-a.mkv"))
    assert _needs_dynamic_mode(source.integrated_lufs, source.true_peak_dbtp)

    output = await produce_compilation(inputs, storage=storage, loudness=TARGETS)
    try:
        loudness = await measure(output)
    finally:
        await cleanup_compilation(inputs.series_id, inputs.compilation_id, storage)

    _assert_on_target(
        loudness.integrated_lufs,
        loudness.true_peak_dbtp,
        tolerance_lu=DYNAMIC_LOUDNESS_TOLERANCE_LU,
        peak_tolerance_db=DYNAMIC_TRUE_PEAK_TOLERANCE_DB,
    )
