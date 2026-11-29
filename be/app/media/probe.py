"""ffprobe helpers: argument lists are built by pure functions and run without a shell."""

import re

from app.errors import FfmpegError
from app.media.ffmpeg import FFMPEG_BINARY, FFPROBE_BINARY, PROGRESS_ARGUMENTS, run_media_tool
from app.media.inputs import MediaInput, input_suffix

PROBE_TIMEOUT_SECONDS = 30.0


def build_duration_arguments(path: MediaInput, *, stream: str | None = None) -> list[str]:
    """ffprobe arguments that print one duration in seconds.

    Without `stream` it is the container duration; with a stream specifier such as `v:0`
    or `a:0` it is that stream's duration.
    """
    selection = (
        ["-select_streams", stream, "-show_entries", "stream=duration"]
        if stream is not None
        else ["-show_entries", "format=duration"]
    )
    return [
        "-v",
        "error",
        *selection,
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]


def parse_duration_ms(output: str) -> int:
    """`5.300000\\n` -> 5300. Raises FfmpegError when ffprobe printed no number."""
    first_line = next((line.strip() for line in output.splitlines() if line.strip()), "")
    try:
        return round(float(first_line) * 1000)
    except ValueError:
        raise FfmpegError("ffprobe did not report a duration.", {"output": output[:200]}) from None


# ffmpeg's progress line with the time reached so far, in microseconds ("N/A" until known).
_OUT_TIME_US = re.compile(r"^out_time_us=(\d+)\s*$", re.MULTILINE)


def build_decoded_duration_arguments(path: MediaInput) -> list[str]:
    """ffmpeg arguments that decode the first audio stream to nothing, reporting progress
    on stdout: the last `out_time_us` is how long the audio really plays."""
    return [
        "-hide_banner",
        *PROGRESS_ARGUMENTS,
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-f",
        "null",
        "-",
    ]


def parse_decoded_duration_ms(output: str) -> int:
    """The last `out_time_us=10130000` of ffmpeg's progress -> 10130. Raises FfmpegError
    when it never reported a time."""
    values = _OUT_TIME_US.findall(output)
    if not values:
        raise FfmpegError(
            "ffmpeg did not report how long the audio plays.", {"output": output[-200:]}
        )
    return round(int(values[-1]) / 1000)


async def probe_decoded_duration_ms(path: MediaInput) -> int:
    """The audio's length measured by decoding it, never read from a header."""
    output = await run_media_tool(
        FFMPEG_BINARY, build_decoded_duration_arguments(path), timeout_seconds=PROBE_TIMEOUT_SECONDS
    )
    return parse_decoded_duration_ms(output.decode(errors="replace"))


def is_measured_by_decoding(path: MediaInput, stream: str | None) -> bool:
    """An MP3's audio is measured by decoding it: one written to a pipe (every Gemini TTS
    MP3 until the length fix) has no Xing/Info header, and ffprobe then guesses its length
    from the first frame's bitrate, seconds off for VBR speech."""
    return input_suffix(path).lower() == ".mp3" and stream in (None, "a:0")


async def probe_duration_ms(path: MediaInput, *, stream: str | None = None) -> int:
    """The length of a file (or of one of its streams); an MP3's audio is decoded to
    measure it."""
    if is_measured_by_decoding(path, stream):
        return await probe_decoded_duration_ms(path)
    output = await run_media_tool(
        FFPROBE_BINARY,
        build_duration_arguments(path, stream=stream),
        timeout_seconds=PROBE_TIMEOUT_SECONDS,
    )
    return parse_duration_ms(output.decode(errors="replace"))


def build_audio_streams_arguments(path: MediaInput) -> list[str]:
    """ffprobe arguments that print one line per audio stream (its index)."""
    return [
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=index",
        "-of",
        "csv=p=0",
        str(path),
    ]


async def probe_has_audio(path: MediaInput) -> bool:
    """Whether the file has at least one audio stream."""
    output = await run_media_tool(
        FFPROBE_BINARY, build_audio_streams_arguments(path), timeout_seconds=PROBE_TIMEOUT_SECONDS
    )
    return bool(output.decode(errors="replace").strip())


def build_dimensions_arguments(path: MediaInput) -> list[str]:
    """ffprobe arguments that print the first video stream's size as `WIDTHxHEIGHT` (an
    image is one video frame)."""
    return [
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "csv=p=0:s=x",
        str(path),
    ]


def parse_dimensions(output: str) -> tuple[int, int]:
    """`1376x768\n` -> (1376, 768). Raises FfmpegError when ffprobe printed no size."""
    first_line = next((line.strip() for line in output.splitlines() if line.strip()), "")
    try:
        width, height = (int(part) for part in first_line.split("x"))
    except ValueError:
        raise FfmpegError("ffprobe did not report a size.", {"output": output[:200]}) from None
    if width <= 0 or height <= 0:
        raise FfmpegError("ffprobe reported an empty size.", {"output": output[:200]})
    return width, height


async def probe_dimensions(path: MediaInput) -> tuple[int, int]:
    output = await run_media_tool(
        FFPROBE_BINARY, build_dimensions_arguments(path), timeout_seconds=PROBE_TIMEOUT_SECONDS
    )
    return parse_dimensions(output.decode(errors="replace"))
