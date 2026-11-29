"""Render progress: ffmpeg `-progress` parsing, the overall percent, throttling, and the
concurrent stdout/stderr reader (against the real ffmpeg)."""

import asyncio
import subprocess
from typing import Any

import pytest

from app.errors import FfmpegError
from app.media.ffmpeg import (
    FFMPEG_BINARY,
    FfmpegProgress,
    ProgressParser,
    run_ffmpeg,
    run_ffmpeg_with_progress,
)
from app.services.progress import ProgressThrottle
from app.services.render_service import MAX_RUNNING_PERCENT, RenderProgress

# A pipe buffer is 64 KiB on Linux and macOS; ffmpeg must be able to write far more.
PIPE_BUFFER_BYTES = 64 * 1024


def _feed(parser: ProgressParser, lines: list[str]) -> list[FfmpegProgress]:
    return [update for line in lines if (update := parser.feed(line)) is not None]


# --- Parsing ------------------------------------------------------------------------------


def test_parser_emits_one_update_per_progress_block() -> None:
    parser = ProgressParser()

    updates = _feed(
        parser,
        [
            "frame=12\n",
            "fps=24.0\n",
            "out_time_us=400000\n",
            "progress=continue\n",
            "frame=30\n",
            "out_time_us=1000000\n",
            "progress=end\n",
        ],
    )

    assert updates == [
        FfmpegProgress(frame=12, out_time_ms=400, is_end=False),
        FfmpegProgress(frame=30, out_time_ms=1000, is_end=True),
    ]


def test_parser_treats_unknown_values_as_none_and_ignores_other_lines() -> None:
    parser = ProgressParser()

    updates = _feed(parser, ["out_time_us=N/A\n", "not a key value\n", "progress=continue\n"])

    assert updates == [FfmpegProgress(frame=None, out_time_ms=None, is_end=False)]


def test_parser_clamps_negative_output_time() -> None:
    parser = ProgressParser()

    updates = _feed(parser, ["out_time_us=-23220\n", "progress=continue\n"])

    assert updates[0].out_time_ms == 0


# --- Overall percent ----------------------------------------------------------------------


def test_clip_progress_counts_frames_across_clips() -> None:
    # 100 + 100 clip frames, stream-copied join worth 5 % of them: 210 units.
    progress = RenderProgress([100, 100], is_final_reencoded=False)

    assert progress.clip_percent(0, 0) == 0
    assert progress.clip_percent(0, 50) == 23  # 50 / 210
    assert progress.clip_percent(1, 0) == 47  # 100 / 210
    assert progress.clip_percent(1, 100) == 95  # 200 / 210
    assert progress.clip_percent(1, 500) == 95  # frames past the clip end are ignored


def test_final_join_counts_as_much_as_the_clips_when_reencoded() -> None:
    progress = RenderProgress([60, 60], is_final_reencoded=True)  # 4 s of video at 30 fps

    assert progress.clip_percent(1, 60) == 50
    assert progress.final_percent(2000) == 75
    assert progress.final_percent(4000) == MAX_RUNNING_PERCENT
    assert progress.final_percent(9000) == MAX_RUNNING_PERCENT


def test_percent_never_reaches_100_while_running() -> None:
    progress = RenderProgress([1], is_final_reencoded=False)

    assert progress.final_percent(10_000) == MAX_RUNNING_PERCENT < 100


# --- Throttling ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


async def test_throttle_reports_at_most_once_per_interval() -> None:
    clock = FakeClock()
    reported: list[int] = []

    async def report(percent: int) -> None:
        reported.append(percent)

    throttle = ProgressThrottle(report, min_interval_seconds=1.0, clock=clock)
    for percent in range(0, 50):
        clock.now = percent / 10  # 10 % per second
        await throttle.update(percent)

    # One report per simulated second of frame updates, not one per frame.
    assert reported == [0, 10, 20, 30, 40]


async def test_throttle_skips_repeated_and_lower_values() -> None:
    clock = FakeClock()
    reported: list[int] = []

    async def report(percent: int) -> None:
        reported.append(percent)

    throttle = ProgressThrottle(report, min_interval_seconds=1.0, clock=clock)
    for percent in (5, 5, 3):
        await throttle.update(percent)
        clock.now += 5

    assert reported == [5]


async def test_throttle_always_reports_completion() -> None:
    clock = FakeClock()
    reported: list[int] = []

    async def report(percent: int) -> None:
        reported.append(percent)

    throttle = ProgressThrottle(report, min_interval_seconds=60.0, clock=clock)
    await throttle.update(10)
    await throttle.update(40)
    await throttle.update(150)

    assert reported == [10, 100]


# --- Running ffmpeg with progress ---------------------------------------------------------

_TEST_SOURCE = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=30:duration=2"]


async def test_progress_is_reported_as_ffmpeg_encodes() -> None:
    updates: list[FfmpegProgress] = []

    async def on_progress(update: FfmpegProgress) -> None:
        updates.append(update)

    await run_ffmpeg_with_progress(
        ["-hide_banner", "-loglevel", "error", *_TEST_SOURCE, "-f", "null", "-"],
        timeout_seconds=60,
        on_progress=on_progress,
    )

    assert updates and updates[-1].is_end
    assert updates[-1].frame == 60
    frames = [update.frame or 0 for update in updates]
    assert frames == sorted(frames)


async def test_heavy_stderr_output_does_not_block_ffmpeg() -> None:
    """ffmpeg blocks once a pipe nobody reads is full; stderr must be drained alongside."""
    # `showinfo` logs one line per frame: about 400 KiB of stderr for 1800 frames.
    source = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=30:duration=60"]
    arguments = ["-hide_banner", "-loglevel", "info", *source, "-vf", "showinfo", "-f", "null", "-"]
    completed = await asyncio.to_thread(
        subprocess.run,
        [FFMPEG_BINARY, *arguments],
        capture_output=True,
        check=True,
        timeout=60,
    )
    stderr_bytes = len(completed.stderr)
    assert stderr_bytes > 4 * PIPE_BUFFER_BYTES  # the test really overfills the pipe

    updates: list[FfmpegProgress] = []

    async def on_progress(update: FfmpegProgress) -> None:
        updates.append(update)

    await run_ffmpeg_with_progress(arguments, timeout_seconds=60, on_progress=on_progress)

    assert updates[-1].is_end


async def test_failure_keeps_only_the_tail_of_stderr() -> None:
    async def on_progress(_update: FfmpegProgress) -> None:
        return None

    with pytest.raises(FfmpegError) as caught:
        await run_ffmpeg_with_progress(
            ["-hide_banner", "-loglevel", "trace", *_TEST_SOURCE, "-f", "no_such_format", "-"],
            timeout_seconds=60,
            on_progress=on_progress,
        )

    stderr = caught.value.details["stderr"]
    assert 0 < len(stderr) <= 1000
    assert "no_such_format" in stderr


async def test_a_failing_callback_stops_ffmpeg_and_propagates() -> None:
    class StopRenderError(Exception):
        pass

    async def on_progress(_update: FfmpegProgress) -> None:
        raise StopRenderError

    source = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=30:duration=60"]
    with pytest.raises(StopRenderError):
        await run_ffmpeg_with_progress(
            ["-hide_banner", "-loglevel", "error", *source, "-f", "null", "-"],
            timeout_seconds=60,
            on_progress=on_progress,
        )


async def test_timeout_kills_ffmpeg() -> None:
    async def on_progress(_update: FfmpegProgress) -> None:
        return None

    # Real time, but short: even an ffmpeg that escaped the kill would end within seconds.
    source = ["-re", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=30:duration=5"]
    with pytest.raises(FfmpegError, match="timed out"):
        await run_ffmpeg_with_progress(
            ["-hide_banner", "-loglevel", "error", *source, "-f", "null", "-"],
            timeout_seconds=0.5,
            on_progress=on_progress,
        )


async def test_ffmpeg_never_reads_the_parents_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[tuple[str, ...], dict[str, object]]] = []
    original = asyncio.create_subprocess_exec

    async def spy(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        started.append((args, kwargs))
        return await original(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)

    async def on_progress(_update: FfmpegProgress) -> None:
        return None

    await run_ffmpeg_with_progress(
        ["-hide_banner", "-loglevel", "error", *_TEST_SOURCE, "-f", "null", "-"],
        timeout_seconds=60,
        on_progress=on_progress,
    )

    ((args, kwargs),) = started
    assert "-nostdin" in args
    assert kwargs["stdin"] == asyncio.subprocess.DEVNULL


@pytest.mark.parametrize("with_progress", [True, False])
async def test_a_cancelled_run_kills_ffmpeg(
    monkeypatch: pytest.MonkeyPatch, with_progress: bool
) -> None:
    processes: list[asyncio.subprocess.Process] = []
    started = asyncio.Event()
    original = asyncio.create_subprocess_exec

    async def spy(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        process = await original(*args, **kwargs)
        processes.append(process)
        started.set()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)

    async def on_progress(_update: FfmpegProgress) -> None:
        return None

    source = ["-re", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=30:duration=5"]
    arguments = ["-hide_banner", "-loglevel", "error", *source, "-f", "null", "-"]
    run = (
        run_ffmpeg_with_progress(arguments, timeout_seconds=60, on_progress=on_progress)
        if with_progress
        else run_ffmpeg(arguments, timeout_seconds=60)
    )
    task = asyncio.create_task(run)
    await started.wait()
    await asyncio.sleep(0.2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert processes[0].returncode is not None
