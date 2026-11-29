"""A clip file may carry its own audio (older Veo clips, uploads). The render must drop it:
the final soundtrack is only our voiceover (CLAUDE.md §8 "Stage 5"), brought to the
loudness target by one constant gain."""

import array
import math
import shutil
import uuid
from pathlib import Path

import pytest

from app.db.enums import ContentStatus, ProjectStage
from app.media.ffmpeg import run_ffmpeg
from app.media.probe import probe_duration_ms
from app.services.render_service import cleanup_render, produce_render
from app.storage.local import LocalStorage
from tests.factories import add_audio, add_clip, add_image, add_scene, make_project

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

CS = ContentStatus
SAMPLE_RATE_HZ = 48000


async def _write(storage: LocalStorage, relative_path: str, arguments: list[str]) -> Path:
    path = storage.resolve(relative_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        ["-hide_banner", "-loglevel", "error", "-y", *arguments, str(path)], timeout_seconds=30
    )
    return path


async def _pcm(path: Path, *, seconds: float) -> array.array[int]:
    """The first `seconds` of a file's audio as mono 16-bit samples at 48 kHz."""
    raw = await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-t",
            str(seconds),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE_HZ),
            "-f",
            "s16le",
            "pipe:1",
        ],
        timeout_seconds=30,
    )
    samples = array.array("h")
    samples.frombytes(raw)
    return samples


def _rms_db(samples: array.array[int]) -> float:
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    return 20 * math.log10(max(math.sqrt(mean_square), 1e-9) / 32768)


def _peak_db(samples: array.array[int]) -> float:
    return 20 * math.log10(max(max(abs(sample) for sample in samples), 1) / 32768)


async def test_the_render_keeps_only_our_voiceover(storage: LocalStorage) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    scene = add_scene(project)
    scene.id = uuid.uuid4()
    add_image(scene, CS.approved)
    audio = add_audio(scene, CS.approved)
    clip = add_clip(scene, CS.approved, segment_seconds=[4])

    # Our voiceover: a quiet 440 Hz tone. The clip's own audio: full-scale noise, as loud as
    # anything a video model could generate.
    audio.file_path = "voiceover.mp3"
    voiceover = await _write(
        storage,
        audio.file_path,
        ["-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-af", "volume=-30dB"],
    )
    audio.duration_ms = await probe_duration_ms(voiceover)
    clip.file_path = "clip.mp4"
    loud_clip = await _write(
        storage,
        clip.file_path,
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=128x72:rate=24:duration=4",
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=amplitude=1:duration=4",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
        ],
    )
    clip.duration_ms = await probe_duration_ms(loud_clip)
    assert _peak_db(await _pcm(loud_clip, seconds=2)) > -3

    output = await produce_render(project, storage=storage, burn_subtitles=False)
    try:
        rendered = await _pcm(output, seconds=10)
        ours = await _pcm(voiceover, seconds=10)
    finally:
        await cleanup_render(project, storage)

    # Voiceover length + 300 ms padding, whole frames: the scene length, not the clip's 4 s.
    assert abs(len(rendered) - len(ours) - SAMPLE_RATE_HZ * 3 // 10) < SAMPLE_RATE_HZ // 20
    spoken = rendered[: len(ours)]
    padding = rendered[len(ours) + SAMPLE_RATE_HZ // 20 :]
    # The voiceover's shape at another level (the loudness gain): a pure tone keeps its
    # crest factor (peak over RMS, 3 dB); the clip's noise mixed in would change it.
    crest_db = _peak_db(ours) - _rms_db(ours)
    assert abs((_peak_db(spoken) - _rms_db(spoken)) - crest_db) < 1.0
    assert _rms_db(spoken) > _rms_db(ours) + 6  # the quiet voiceover was brought up
    # After the voiceover the soundtrack is silence, not the clip's audio.
    assert len(padding) > 0
    assert _peak_db(padding) < -60
