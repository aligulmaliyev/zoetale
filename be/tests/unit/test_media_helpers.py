from pathlib import Path

import pytest

from app.errors import FfmpegError
from app.media.ffmpeg import exit_error, failure_reason
from app.media.probe import build_duration_arguments, parse_duration_ms
from app.media.subtitles import format_timestamp, merge_srt, parse_srt


def test_duration_arguments_for_container_and_stream() -> None:
    assert build_duration_arguments(Path("/a.mp4")) == [
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        "/a.mp4",
    ]
    stream_arguments = build_duration_arguments(Path("/a.mp4"), stream="a:0")
    assert stream_arguments[2:6] == ["-select_streams", "a:0", "-show_entries", "stream=duration"]


def test_parse_duration_ms() -> None:
    assert parse_duration_ms("5.300000\n") == 5300
    with pytest.raises(FfmpegError):
        parse_duration_ms("N/A\n")


def test_format_timestamp() -> None:
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3_723_045) == "01:02:03,045"


def test_merge_srt_shifts_and_renumbers_cues() -> None:
    first_cue = "1\n00:00:00,100 --> 00:00:01,500\nHello there.\n"
    first = first_cue + "\n2\n00:00:01,600 --> 00:00:02,000\nBye.\n"
    second = "1\r\n00:00:00,000 --> 00:00:00,900\r\nSecond scene.\r\n"

    merged = merge_srt([(first, 0), (second, 2300)])

    assert merged == (
        "1\n00:00:00,100 --> 00:00:01,500\nHello there.\n\n"
        "2\n00:00:01,600 --> 00:00:02,000\nBye.\n\n"
        "3\n00:00:02,300 --> 00:00:03,200\nSecond scene.\n"
    )


def test_parse_srt_skips_blocks_without_timing() -> None:
    assert parse_srt("garbage\n\n1\n00:00:00,000 --> 00:00:01,000\n\n") == []


def test_an_ffmpeg_failure_names_its_cause_and_keeps_the_stderr_tail() -> None:
    stderr = (
        "Input #0, matroska,webm, from 'clip-000.mkv':\n"
        "[Parsed_aresample_1 @ 0x5ae08ee0cc80] Cannot select channel layout for the link\n"
        "Error reinitializing filters!\n"
        "Conversion failed!\n"
    )

    error = exit_error("ffmpeg", 1, stderr)

    assert error.message == "ffmpeg exited with code 1: Cannot select channel layout for the link"
    assert error.details["stderr"] == stderr.strip()


def test_a_failure_reason_falls_back_to_the_last_line_and_is_short() -> None:
    assert failure_reason("") == ""
    assert failure_reason("frame=  10\nsomething odd happened\n") == "something odd happened"
    assert len(failure_reason("Error: " + "x" * 500)) == 200
    assert exit_error("ffprobe", 1, "  \n").message == "ffprobe exited with code 1"
