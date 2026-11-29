"""Stored speech never clips (release 1.9): a TTS file whose true peak is above
`SPEECH_TRUE_PEAK_DBTP` goes through a true-peak limiter before it is stored.

The true peak comes from `loudnorm`'s pass-1 report (`input_tp`), which also names the
file's sample rate. Only a file over the limit is encoded again: oversampled 4 times (true peak,
not sample peak), `alimiter` with its lookahead compensated (`latency`), so the length stays
exact, then back to the file's own rate and to MP3 in a file (its length header, as
`build_wav_to_mp3_arguments`). It reads a file too: from a pipe the decoder keeps the
encoder's padding and the speech would come out longer (24 ms seen). The limiter sits
`_LIMIT_HEADROOM_DB` under the target: the MP3 encode overshoots it a little.
"""

import asyncio
import re
import tempfile
from pathlib import Path

from app.media.ffmpeg import MP3_VBR_QUALITY, run_ffmpeg, run_ffmpeg_for_stderr
from app.media.loudness import LoudnessTargets, measure_filter, parse_loudnorm_report

SPEECH_TRUE_PEAK_DBTP = -1.5
_LIMIT_HEADROOM_DB = 0.5
_OVERSAMPLING = 4
_ATTACK_MS = 1
_RELEASE_MS = 50
_TIMEOUT_SECONDS = 120.0
_SAMPLE_RATE = re.compile(r"Audio: [^,]+, (\d+) Hz")


def build_peak_measure_arguments() -> list[str]:
    """MP3 on stdin; its `loudnorm` report (with `input_tp`) and stream line on stderr."""
    return [
        "-hide_banner",
        "-nostats",
        "-f",
        "mp3",
        "-i",
        "pipe:0",
        "-af",
        measure_filter(LoudnessTargets()),
        "-f",
        "null",
        "-",
    ]


def parse_sample_rate_hz(stderr: str) -> int | None:
    """The input's sample rate from ffmpeg's stream line, or None."""
    match = _SAMPLE_RATE.search(stderr)
    return int(match.group(1)) if match else None


def limiter_filter(sample_rate_hz: int, *, true_peak_dbtp: float = SPEECH_TRUE_PEAK_DBTP) -> str:
    """Oversampled true-peak limiting at the file's own rate, the length kept (pure)."""
    limit = 10 ** ((true_peak_dbtp - _LIMIT_HEADROOM_DB) / 20)
    return (
        f"aresample={sample_rate_hz * _OVERSAMPLING},"
        f"alimiter=limit={limit:.4f}:level=false:attack={_ATTACK_MS}:release={_RELEASE_MS}"
        f":latency=true,aresample={sample_rate_hz}"
    )


def build_peak_limit_arguments(
    sample_rate_hz: int, input_path: Path, output_path: Path
) -> list[str]:
    """MP3 file -> limited MP3 in `output_path` (files both: the padding trimmed on the way
    in, the length header written on the way out)."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-vn",
        "-af",
        limiter_filter(sample_rate_hz),
        "-codec:a",
        "libmp3lame",
        "-q:a",
        str(MP3_VBR_QUALITY),
        "-f",
        "mp3",
        "-y",
        str(output_path),
    ]


def needs_limiting(true_peak_dbtp: float) -> bool:
    return true_peak_dbtp > SPEECH_TRUE_PEAK_DBTP


async def limit_speech_peaks(audio_mp3: bytes) -> bytes:
    """The MP3 as it is when its true peak is within the limit (or it is silence),
    otherwise limited to it with the same length."""
    stderr = await run_ffmpeg_for_stderr(
        build_peak_measure_arguments(), timeout_seconds=_TIMEOUT_SECONDS, input_bytes=audio_mp3
    )
    measured = parse_loudnorm_report(stderr)
    sample_rate_hz = parse_sample_rate_hz(stderr)
    if measured is None or sample_rate_hz is None or not needs_limiting(measured.true_peak_dbtp):
        return audio_mp3
    with tempfile.TemporaryDirectory() as directory:
        input_path, output_path = Path(directory) / "in.mp3", Path(directory) / "out.mp3"
        await asyncio.to_thread(input_path.write_bytes, audio_mp3)
        await run_ffmpeg(
            build_peak_limit_arguments(sample_rate_hz, input_path, output_path),
            timeout_seconds=_TIMEOUT_SECONDS,
        )
        return await asyncio.to_thread(output_path.read_bytes)
