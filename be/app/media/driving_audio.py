"""The audio that drives a lip-sync clip (M25). Pure functions.

The talking-head model moves the lips of the face in the image along with this audio, and
the clip lasts as long as it. So it is the scene's speech on the render's own timeline,
padded with silence to the scene length (audio + the render's padding):
- a narration scene: its approved voiceover from the start;
- an episode scene: its dialogue laid out with the render's gaps (`media/dialogue.py`),
  keeping only the lines of the one character in the picture who speaks; every other line
  (the narrator, characters off screen) is silence of the same length, so the lips move
  only while that character speaks, and in sync with the render's mix.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.media.dialogue import dialogue_segments
from app.media.inputs import MediaInput

# What the worker's speech encoder (wav2vec2) takes: 16 kHz mono 16-bit PCM.
DRIVING_SAMPLE_RATE_HZ = 16000
DRIVING_MIME_TYPE = "audio/wav"


@dataclass(frozen=True)
class DrivingSpan:
    """One kept line: the `index` of its audio input, where it starts in the scene, and
    how long it speaks."""

    index: int
    offset_ms: int
    duration_ms: int


def narration_spans(duration_ms: int) -> list[DrivingSpan]:
    return [DrivingSpan(index=0, offset_ms=0, duration_ms=duration_ms)]


def dialogue_spans(
    speaker_ids: Sequence[uuid.UUID | None],
    durations_ms: Sequence[int],
    *,
    speaker_id: uuid.UUID,
    same_speaker_gap_ms: int,
    speaker_change_gap_ms: int,
) -> list[DrivingSpan]:
    """The lines of `speaker_id`, at the offsets the render plays them (every line,
    whoever speaks it, still takes its place on the timeline)."""
    segments = dialogue_segments(
        speaker_ids,
        durations_ms,
        same_speaker_gap_ms=same_speaker_gap_ms,
        speaker_change_gap_ms=speaker_change_gap_ms,
    )
    return [
        DrivingSpan(index=index, offset_ms=segment.offset_ms, duration_ms=segment.duration_ms)
        for index, (speaker, segment) in enumerate(zip(speaker_ids, segments, strict=True))
        if speaker == speaker_id
    ]


def _seconds(milliseconds: int) -> str:
    return f"{milliseconds / 1000:.3f}"


def build_driving_audio_arguments(
    *, inputs: Sequence[tuple[MediaInput, DrivingSpan]], total_ms: int, output_path: Path
) -> list[str]:
    """Silence of `total_ms` with each kept line mixed in at its offset (cut to its
    measured length), as 16 kHz mono WAV."""
    if total_ms <= 0:
        raise ValueError("The driving audio has a positive length.")
    arguments = [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-t",
        _seconds(total_ms),
        "-i",
        f"anullsrc=r={DRIVING_SAMPLE_RATE_HZ}:cl=mono",
    ]
    filters: list[str] = []
    labels = ["[0:a]"]
    for number, (path, span) in enumerate(inputs, start=1):
        arguments += ["-i", str(path)]
        filters.append(
            f"[{number}:a]aresample={DRIVING_SAMPLE_RATE_HZ},"
            "aformat=sample_fmts=s16:channel_layouts=mono,"
            f"atrim=end={_seconds(span.duration_ms)},asetpts=N/SR/TB,"
            f"adelay={span.offset_ms}:all=1[line{number}]"
        )
        labels.append(f"[line{number}]")
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0,"
        f"atrim=end={_seconds(total_ms)},"
        "aformat=sample_fmts=s16:channel_layouts=mono[driving]"
    )
    return [
        *arguments,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[driving]",
        "-ar",
        str(DRIVING_SAMPLE_RATE_HZ),
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
