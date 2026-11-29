"""M33: a speech file's median pitch (F0), for the voice consistency check (pure).

The audio is decoded by ffmpeg to 16 kHz mono float samples; each 25 ms frame (10 ms hop)
whose level is close enough to the loudest frame gets the lag of its strongest normalized
autocorrelation in the speech range (60-400 Hz). Its median over the voiced frames is the
measure. Silence (placeholder speech) has no voiced frames: no result.
"""

from typing import Final

import numpy as np
from numpy.typing import NDArray

PITCH_SAMPLE_RATE: Final = 16_000
MIN_F0_HZ: Final = 60.0
MAX_F0_HZ: Final = 400.0
FRAME_SECONDS: Final = 0.025
HOP_SECONDS: Final = 0.010
# A frame counts as voiced when its normalized autocorrelation peak reaches this.
VOICING_THRESHOLD: Final = 0.6
# Frames quieter than this share of the loudest frame's level are not measured.
LEVEL_FLOOR: Final = 0.05
# Fewer voiced frames than this (0.2 s) give no result.
MIN_VOICED_FRAMES: Final = 20
# Among lags within this share of the best peak, the shortest wins (no octave drops).
OCTAVE_TOLERANCE: Final = 0.9


def build_decode_pcm_arguments() -> list[str]:
    """ffmpeg arguments: any audio on stdin to 16 kHz mono 32-bit float samples on stdout."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-ac",
        "1",
        "-ar",
        str(PITCH_SAMPLE_RATE),
        "-f",
        "f32le",
        "pipe:1",
    ]


def samples_from_pcm(data: bytes) -> NDArray[np.float32]:
    """The decoder's output as samples."""
    usable = len(data) - len(data) % 4
    return np.frombuffer(data[:usable], dtype="<f4").astype(np.float32)


def median_f0(samples: NDArray[np.float32], sample_rate: int = PITCH_SAMPLE_RATE) -> float | None:
    """The median F0 in Hz of the voiced frames, or None with too few of them."""
    window = round(FRAME_SECONDS * sample_rate)
    hop = round(HOP_SECONDS * sample_rate)
    lag_min = int(np.floor(sample_rate / MAX_F0_HZ))
    lag_max = int(np.ceil(sample_rate / MIN_F0_HZ))
    span = window + lag_max
    if samples.size < span:
        return None
    signal = samples.astype(np.float64)
    starts = range(0, signal.size - span + 1, hop)
    levels = np.array([np.sqrt(np.mean(signal[start : start + window] ** 2)) for start in starts])
    if levels.size == 0 or levels.max() <= 1e-4:
        return None
    floor = max(levels.max() * LEVEL_FLOOR, 1e-4)
    pitches: list[float] = []
    for start, level in zip(starts, levels, strict=True):
        if level < floor:
            continue
        lag = _best_lag(signal[start : start + span], window, lag_min, lag_max)
        if lag is not None:
            pitches.append(sample_rate / lag)
    if len(pitches) < MIN_VOICED_FRAMES:
        return None
    return float(np.median(pitches))


def _best_lag(frame: NDArray[np.float64], window: int, lag_min: int, lag_max: int) -> int | None:
    head = frame[:window] - frame[:window].mean()
    shifted = np.lib.stride_tricks.sliding_window_view(frame, window)[lag_min : lag_max + 1]
    shifted = shifted - shifted.mean(axis=1, keepdims=True)
    energies = np.sqrt(np.sum(head**2) * np.sum(shifted**2, axis=1))
    with np.errstate(divide="ignore", invalid="ignore"):
        correlation = np.where(energies > 0, shifted @ head / energies, 0.0)
    best = float(correlation.max())
    if best < VOICING_THRESHOLD:
        return None
    # The shortest peak almost as strong as the best: one period, not two of them.
    inner = correlation[1:-1]
    is_peak = (inner >= correlation[:-2]) & (inner >= correlation[2:])
    peaks = np.flatnonzero(is_peak & (inner >= best * OCTAVE_TOLERANCE)) + 1
    index = int(peaks[0]) if peaks.size else int(correlation.argmax())
    return lag_min + index


def difference_percent(median_hz: float, reference_hz: float) -> float:
    """How far a median is from the reference, in percent of the reference."""
    return abs(median_hz - reference_hz) / reference_hz * 100
