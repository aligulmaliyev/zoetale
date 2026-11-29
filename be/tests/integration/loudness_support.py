"""Independent loudness measurement for tests: ffmpeg's `ebur128` filter (not `loudnorm`,
which the code under test uses)."""

import re
from dataclasses import dataclass
from pathlib import Path

from app.media.ffmpeg import run_ffmpeg_for_stderr

_INTEGRATED = re.compile(r"I:\s+(-?[\d.]+|-inf) LUFS")
_TRUE_PEAK = re.compile(r"Peak:\s+(-?[\d.]+|-inf) dBFS")
_CHANNEL_PEAK = re.compile(r"Peak level dB:\s+(-?[\d.]+|-inf)")


@dataclass(frozen=True)
class Loudness:
    integrated_lufs: float
    true_peak_dbtp: float


async def measure(path: Path) -> Loudness:
    """Integrated loudness and true peak of a file's audio (the ebur128 summary)."""
    stderr = await run_ffmpeg_for_stderr(
        [
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true:framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        timeout_seconds=60,
    )
    summary = stderr[stderr.rfind("Summary:") :]
    integrated = _INTEGRATED.findall(summary)
    true_peak = _TRUE_PEAK.findall(summary)
    assert integrated and true_peak, summary
    return Loudness(float(integrated[-1]), float(true_peak[-1]))


async def channel_peaks_db(path: Path) -> list[float]:
    """The sample peak of each audio channel, in dBFS."""
    stderr = await run_ffmpeg_for_stderr(
        ["-hide_banner", "-nostats", "-i", str(path), "-af", "astats", "-f", "null", "-"],
        timeout_seconds=60,
    )
    # One value per channel, then the overall one.
    return [float(value) for value in _CHANNEL_PEAK.findall(stderr)[:-1]]
