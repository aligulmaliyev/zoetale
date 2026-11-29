"""M33: the frames a clip check looks at (pure)."""

from pathlib import Path
from typing import Final

from app.media.inputs import MediaInput

# Frames are scaled to this width (height kept in proportion, even).
REVIEW_FRAME_WIDTH_PX: Final = 512


# M37: a frame this close to the clip's end may be black (the last frame of an encode).
_END_MARGIN_SECONDS = 0.07


def check_frame_seconds(
    duration_ms: int, cut_ms: int, *, step_seconds: float, max_frames: int
) -> list[float]:
    """M37: frame times of a clip check, from 0 (the clip's own first frame, what later
    frames are compared with) every `step_seconds` up to the cut point (`cut_ms`, never
    past the clip), the cut point itself last. A cut too long for `max_frames` spreads
    them evenly instead."""
    duration = max(duration_ms, 1) / 1000
    cut = max(min(cut_ms / 1000, duration - _END_MARGIN_SECONDS), 0.0)
    if cut <= 0:
        return [0.0]
    times = [index * step_seconds for index in range(int(cut / step_seconds + 1e-9) + 1)]
    if cut - times[-1] > _END_MARGIN_SECONDS:
        times.append(cut)
    if len(times) > max_frames:
        times = [cut * index / (max_frames - 1) for index in range(max_frames)]
    return [round(time, 3) for time in times]


def build_review_frame_arguments(
    *, video_path: MediaInput, seconds: float, output_path: Path
) -> list[str]:
    """One frame of a video at `seconds` as a JPEG, REVIEW_FRAME_WIDTH_PX wide."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{seconds:.3f}",
        "-i",
        str(video_path),
        "-an",
        "-frames:v",
        "1",
        "-vf",
        f"scale={REVIEW_FRAME_WIDTH_PX}:-2",
        "-q:v",
        "4",
        "-f",
        "image2",
        str(output_path),
    ]
