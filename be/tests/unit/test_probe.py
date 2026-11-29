from pathlib import Path

import pytest

from app.errors import FfmpegError
from app.media.ffmpeg import FFPROBE_BINARY, run_ffmpeg, run_media_tool
from app.media.probe import (
    build_decoded_duration_arguments,
    build_duration_arguments,
    is_measured_by_decoding,
    parse_decoded_duration_ms,
    parse_duration_ms,
    probe_duration_ms,
)

TONE_MS = 7713


def test_decoded_duration_decodes_the_first_audio_stream_to_nothing() -> None:
    arguments = build_decoded_duration_arguments(Path("/s/audio/v2.mp3"))

    assert arguments[arguments.index("-i") + 1] == "/s/audio/v2.mp3"
    assert arguments[arguments.index("-map") + 1] == "0:a:0"
    assert arguments[arguments.index("-progress") + 1] == "pipe:1"
    assert "-nostdin" in arguments
    assert arguments[-3:] == ["-f", "null", "-"]


def test_decoded_duration_is_the_last_time_reported() -> None:
    output = (
        "out_time_us=N/A\nprogress=continue\n"
        "out_time_us=5000000\nprogress=continue\n"
        "out_time_us=10130000\nprogress=end\n"
    )

    assert parse_decoded_duration_ms(output) == 10130


@pytest.mark.parametrize("output", ["", "out_time_us=N/A\nprogress=end\n", "garbage"])
def test_no_time_reported_is_an_error(output: str) -> None:
    with pytest.raises(FfmpegError):
        parse_decoded_duration_ms(output)


@pytest.mark.parametrize(
    ("name", "stream", "expected"),
    [
        ("v1.mp3", None, True),
        ("V1.MP3", "a:0", True),
        ("v1.mp3", "v:0", False),
        ("render.mp4", None, False),
        ("driving.wav", None, False),
    ],
)
def test_only_mp3_audio_is_measured_by_decoding(
    name: str, stream: str | None, expected: bool
) -> None:
    assert is_measured_by_decoding(Path(name), stream) is expected


async def test_an_mp3_without_length_header_is_measured_by_decoding(tmp_path: Path) -> None:
    # Encoded to a pipe, as every Gemini TTS MP3 was before the fix: no Xing/Info header.
    piped = await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=220:sample_rate=24000:duration={TONE_MS / 1000}",
            "-ac",
            "1",
            "-codec:a",
            "libmp3lame",
            "-q:a",
            "4",
            "-f",
            "mp3",
            "pipe:1",
        ],
        timeout_seconds=30,
    )
    path = tmp_path / "v1.mp3"
    path.write_bytes(piped)

    header = await run_media_tool(
        FFPROBE_BINARY, build_duration_arguments(path), timeout_seconds=30
    )
    measured = await probe_duration_ms(path)

    # ffprobe's guess is far off; decoding plays the whole tone plus the encoder's few
    # milliseconds of padding (no header tells the decoder to trim them).
    assert abs(parse_duration_ms(header.decode()) - TONE_MS) > 300
    assert TONE_MS <= measured <= TONE_MS + 120
