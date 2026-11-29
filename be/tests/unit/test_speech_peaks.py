from pathlib import Path

from app.media.speech_peaks import (
    build_peak_limit_arguments,
    build_peak_measure_arguments,
    limiter_filter,
    needs_limiting,
    parse_sample_rate_hz,
)


def test_speech_is_limited_oversampled_at_its_own_rate_with_its_length_kept() -> None:
    assert limiter_filter(24000) == (
        "aresample=96000,"
        "alimiter=limit=0.7943:level=false:attack=1:release=50:latency=true,"
        "aresample=24000"
    )


def test_the_limited_speech_is_written_as_mp3_to_a_file() -> None:
    arguments = build_peak_limit_arguments(44100, Path("/t/in.mp3"), Path("/t/speech.mp3"))
    assert arguments == [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "/t/in.mp3",
        "-vn",
        "-af",
        "aresample=176400,"
        "alimiter=limit=0.7943:level=false:attack=1:release=50:latency=true,"
        "aresample=44100",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "4",
        "-f",
        "mp3",
        "-y",
        "/t/speech.mp3",
    ]


def test_the_measurement_reads_the_true_peak_and_the_sample_rate() -> None:
    arguments = build_peak_measure_arguments()
    assert (
        arguments[arguments.index("-af") + 1] == "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json"
    )
    assert arguments[-3:] == ["-f", "null", "-"]
    stream = "  Stream #0:0: Audio: mp3 (mp3float), 24000 Hz, mono, fltp, 64 kb/s"
    assert parse_sample_rate_hz(stream) == 24000
    assert parse_sample_rate_hz("no stream") is None


def test_only_speech_over_the_limit_is_limited() -> None:
    assert needs_limiting(1.55)
    assert needs_limiting(-1.4)
    assert not needs_limiting(-1.5)
    assert not needs_limiting(-6.0)
