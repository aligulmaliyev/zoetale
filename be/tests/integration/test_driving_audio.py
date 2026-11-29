"""The audio that drives a lip-sync clip (M25): only the speaking character's lines, at the
render's own offsets, silence everywhere else, padded to the scene length."""

import array
import shutil
import uuid
from pathlib import Path

import pytest

from app.media.dialogue import dialogue_segments
from app.media.driving_audio import (
    DRIVING_SAMPLE_RATE_HZ,
    DrivingSpan,
    build_driving_audio_arguments,
    dialogue_spans,
    narration_spans,
)
from app.media.ffmpeg import run_ffmpeg
from app.media.probe import probe_duration_ms

ADA, BOB = uuid.uuid4(), uuid.uuid4()
SPEAKERS: list[uuid.UUID | None] = [ADA, None, ADA, BOB]
DURATIONS = [1000, 2000, 1500, 800]


def test_only_the_speaking_characters_lines_are_kept_at_the_render_offsets() -> None:
    spans = dialogue_spans(
        SPEAKERS, DURATIONS, speaker_id=ADA, same_speaker_gap_ms=350, speaker_change_gap_ms=550
    )
    segments = dialogue_segments(
        SPEAKERS, DURATIONS, same_speaker_gap_ms=350, speaker_change_gap_ms=550
    )

    # Every line still takes its place: Ada's second line starts after the narrator's.
    assert spans == [
        DrivingSpan(index=0, offset_ms=0, duration_ms=1000),
        DrivingSpan(index=2, offset_ms=4100, duration_ms=1500),
    ]
    assert [span.offset_ms for span in spans] == [segments[0].offset_ms, segments[2].offset_ms]
    assert narration_spans(5200) == [DrivingSpan(index=0, offset_ms=0, duration_ms=5200)]


def test_the_driving_audio_has_a_positive_length() -> None:
    with pytest.raises(ValueError):
        build_driving_audio_arguments(inputs=[], total_ms=0, output_path=Path("out.wav"))


def _peak(samples: array.array[int], start_ms: int, end_ms: int) -> int:
    rate = DRIVING_SAMPLE_RATE_HZ // 1000
    return max(abs(sample) for sample in samples[start_ms * rate : end_ms * rate])


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")
async def test_the_rendered_driving_audio_is_silent_while_others_speak(tmp_path: Path) -> None:
    lines = []
    for index, duration_ms in enumerate(DURATIONS):
        path = tmp_path / f"line-{index}.mp3"
        await run_ffmpeg(
            [
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:sample_rate=24000:duration={duration_ms / 1000}",
                "-ac",
                "1",
                str(path),
            ],
            timeout_seconds=30,
        )
        lines.append(path)
    spans = dialogue_spans(
        SPEAKERS, DURATIONS, speaker_id=ADA, same_speaker_gap_ms=350, speaker_change_gap_ms=550
    )
    output = tmp_path / "driving.wav"

    await run_ffmpeg(
        build_driving_audio_arguments(
            inputs=[(lines[span.index], span) for span in spans],
            total_ms=7300,
            output_path=output,
        ),
        timeout_seconds=30,
    )

    assert abs(await probe_duration_ms(output) - 7300) <= 5
    raw = await run_ffmpeg(
        ["-hide_banner", "-loglevel", "error", "-i", str(output), "-f", "s16le", "pipe:1"],
        timeout_seconds=30,
    )
    samples = array.array("h", raw)
    assert _peak(samples, 100, 900) > 1000  # Ada (ffmpeg sine: 1/8 of full scale)
    assert _peak(samples, 1100, 4000) == 0  # the narrator: silence
    assert _peak(samples, 4200, 5500) > 1000  # Ada again
    assert _peak(samples, 5700, 7300) == 0  # Bob: silence, then the padding
