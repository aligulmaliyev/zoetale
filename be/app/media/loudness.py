"""Two-pass EBU R128 loudness normalization with ffmpeg `loudnorm` (pure helpers, and
`measure_loudness`, which runs pass 1).

Pass 1 measures the final mix (`measure_filter`, JSON report on stderr, read with
`parse_loudnorm_report`); pass 2 applies one constant gain from that measurement
(`normalize_filter`, `linear=true`), so the mix keeps its dynamics and reaches the target
without clipping past the true peak limit. Used by the episode render and the compilation.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from app.media.ffmpeg import AUDIO_SAMPLE_RATE_HZ, run_ffmpeg_for_stderr

# Anything quieter than this (integrated) is treated as silence: nothing to normalize.
SILENCE_LUFS = -70.0
# `loudnorm` works at 192 kHz internally; the output goes back to the render's rate, as
# stereo. The scene parts are PCM in Matroska, which keeps no channel layout ("2 channels",
# unknown): when `loudnorm` cannot apply one linear gain (the peak would pass the limit) it
# falls back to dynamic mode, and ffmpeg 5.1 (the release image) then cannot choose a
# layout for the encoder ("Cannot select channel layout"). Naming it ends the chain.
_RESAMPLE = f"aresample={AUDIO_SAMPLE_RATE_HZ},aformat=channel_layouts=stereo"


@dataclass(frozen=True)
class LoudnessTargets:
    """LOUDNESS_TARGET_LUFS, LOUDNESS_TRUE_PEAK_DBTP, LOUDNESS_RANGE_LU."""

    integrated_lufs: float = -16.0
    true_peak_dbtp: float = -1.5
    loudness_range_lu: float = 11.0

    def filter_options(self) -> str:
        return (
            f"I={self.integrated_lufs:g}:TP={self.true_peak_dbtp:g}:LRA={self.loudness_range_lu:g}"
        )


@dataclass(frozen=True)
class LoudnessMeasurement:
    """What pass 1 measured (the `input_*` values and the offset of the report)."""

    integrated_lufs: float
    true_peak_dbtp: float
    loudness_range_lu: float
    threshold_lufs: float
    target_offset_lu: float


def measure_filter(targets: LoudnessTargets) -> str:
    """Pass 1: measure only; the report is printed as JSON (at log level `info`)."""
    return f"loudnorm={targets.filter_options()}:print_format=json"


def parse_loudnorm_report(stderr: str) -> LoudnessMeasurement | None:
    """The measurement from pass 1's stderr, or None for silence (ffmpeg reports `-inf`).

    Raises ValueError when stderr holds no loudnorm report.
    """
    start, end = stderr.rfind("{"), stderr.rfind("}")
    if start == -1 or end < start:
        raise ValueError("No loudnorm report in the ffmpeg output.")
    try:
        report = json.loads(stderr[start : end + 1])
        values = {
            name: float(report[name])
            for name in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        }
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Unreadable loudnorm report: {error}") from error
    integrated = values["input_i"]
    if not math.isfinite(integrated) or integrated < SILENCE_LUFS:
        return None
    return LoudnessMeasurement(
        integrated_lufs=integrated,
        true_peak_dbtp=values["input_tp"] if math.isfinite(values["input_tp"]) else -99.0,
        loudness_range_lu=values["input_lra"] if math.isfinite(values["input_lra"]) else 0.0,
        threshold_lufs=values["input_thresh"] if math.isfinite(values["input_thresh"]) else -70.0,
        target_offset_lu=values["target_offset"] if math.isfinite(values["target_offset"]) else 0.0,
    )


def normalize_filter(targets: LoudnessTargets, measured: LoudnessMeasurement | None) -> str:
    """Pass 2: one linear gain from the measurement, then back to the render's sample rate,
    as stereo. Silence (`measured` None) is only resampled."""
    if measured is None:
        return _RESAMPLE
    return (
        f"loudnorm={targets.filter_options()}"
        f":measured_I={measured.integrated_lufs:.2f}"
        f":measured_TP={measured.true_peak_dbtp:.2f}"
        f":measured_LRA={measured.loudness_range_lu:.2f}"
        f":measured_thresh={measured.threshold_lufs:.2f}"
        f":offset={measured.target_offset_lu:.2f}"
        f":linear=true:print_format=none,{_RESAMPLE}"
    )


async def measure_loudness(
    arguments: list[str], *, timeout_seconds: float, cwd: Path | None = None
) -> LoudnessMeasurement | None:
    """Run a pass-1 command (e.g. `build_concat_loudness_arguments`) and read its report."""
    stderr = await run_ffmpeg_for_stderr(arguments, timeout_seconds=timeout_seconds, cwd=cwd)
    return parse_loudnorm_report(stderr)
