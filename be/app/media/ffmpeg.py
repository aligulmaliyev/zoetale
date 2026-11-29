import asyncio
import contextlib
import math
import re
import shutil
import subprocess
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal, cast

from app.errors import FfmpegError
from app.media.inputs import MediaInput, network_arguments, read_small_text

FFMPEG_BINARY = "ffmpeg"
FFPROBE_BINARY = "ffprobe"
FILTER_LIST_TIMEOUT_SECONDS = 10.0
_MAX_STDERR_CHARS = 1000
# The reason an ffmpeg failure names in its message (`failure_reason`).
_MAX_REASON_CHARS = 200
# `[Parsed_aresample_1 @ 0x5ae08ee0cc80] ` before a filter's or demuxer's message.
_LOG_PREFIX = re.compile(r"^\[[^\]]+ @ 0x[0-9a-f]+\]\s*")
_ERROR_WORDS = re.compile(
    r"error|invalid|cannot|can't|could not|unable|failed|no such|not found|does not|"
    r"unknown|unsupported|denied|returned|too (?:many|few|large|small)",
    re.IGNORECASE,
)
# Bytes of stderr kept while ffmpeg runs (enough for `_MAX_STDERR_CHARS` of UTF-8 text).
_STDERR_TAIL_BYTES = _MAX_STDERR_CHARS * 4
_STDERR_CHUNK_BYTES = 64 * 1024
# Machine-readable progress blocks on stdout instead of the interactive status line.
# `-nostdin`: ffmpeg never reads keyboard commands from an inherited stdin (a terminal or an
# open pipe could otherwise stall it); stdin is /dev/null as well.
PROGRESS_ARGUMENTS = ("-nostdin", "-progress", "pipe:1", "-nostats")

RenderAspectRatio = Literal["16:9", "9:16"]
RENDER_SIZES_PX: dict[RenderAspectRatio, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
}
RENDER_FPS = 30
# Clip (and render) sizes per resolution: 720p clips are rendered at 720p, never upscaled.
VIDEO_SIZES_PX: dict[str, dict[RenderAspectRatio, tuple[int, int]]] = {
    "720p": {"16:9": (1280, 720), "9:16": (720, 1280)},
    "1080p": {"16:9": (1920, 1080), "9:16": (1080, 1920)},
}
# The placeholder clip plays at Wan 2.2's frame rate (M27: it stands in for Wan).
PLACEHOLDER_VIDEO_FPS = 16
# The placeholder clip's "generated" sound: quiet brown noise, the same on every run.
PLACEHOLDER_AMBIENCE_SOURCE = (
    "anoisesrc=color=brown:amplitude=0.05:seed=7:sample_rate=48000:duration={seconds}"
)
CLIP_PADDING_MS = 300
ZOOM_UPSCALE_FACTOR = 4
MAX_ZOOM = 1.15
AUDIO_SAMPLE_RATE_HZ = 48000
# TTS speech is mono. It becomes stereo with the voice at full level on both channels: an
# `aformat` upmix would route it through the centre channel at -3 dB.
SPEECH_TO_STEREO = "aformat=channel_layouts=mono,pan=stereo|c0=c0|c1=c0"
# `atempo` accepts factors from 0.5; clips are slowed by at most VIDEO_MAX_SLOWDOWN.
MIN_ATEMPO = 0.5
AMBIENCE_BITRATE = "160k"
AUDIO_BITRATE = "192k"
# libmp3lame VBR quality for converted TTS audio: 0 (best) .. 9; 4 is transparent for speech.
MP3_VBR_QUALITY = 4
# M45: the mix fades out over this long before the end card.
END_FADE_MS = 200
H264_ARGUMENTS = ("-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p")
_SAFE_FILE_NAME = re.compile(r"[A-Za-z0-9_.-]+")


def is_ffmpeg_available() -> bool:
    """True when both ffmpeg and ffprobe are on PATH."""
    return all(shutil.which(binary) is not None for binary in (FFMPEG_BINARY, FFPROBE_BINARY))


@cache
def has_ffmpeg_filter(name: str) -> bool:
    """True when the local ffmpeg build includes filter `name` (e.g. `drawtext`).

    Blocking and cached: call it once via `asyncio.to_thread`.
    """
    try:
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [FFMPEG_BINARY, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=FILTER_LIST_TIMEOUT_SECONDS,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return any(_filter_name(line) == name for line in result.stdout.splitlines())


def _filter_name(line: str) -> str | None:
    """Filter name from one `ffmpeg -filters` row: `<flags> <name> <in->out> <description>`."""
    columns = line.split()
    return columns[1] if len(columns) >= 3 and "->" in columns[2] else None


async def run_ffmpeg(
    arguments: list[str],
    *,
    timeout_seconds: float,
    cwd: Path | None = None,
    input_bytes: bytes | None = None,
) -> bytes:
    """Run ffmpeg with an argument list (never a shell string) and return its stdout.

    `input_bytes` is written to stdin (for `-i pipe:0`)."""
    return await run_media_tool(
        FFMPEG_BINARY, arguments, timeout_seconds=timeout_seconds, cwd=cwd, input_bytes=input_bytes
    )


async def run_ffmpeg_to_file(
    build_arguments: Callable[[Path], list[str]],
    *,
    file_name: str,
    timeout_seconds: float,
    input_bytes: bytes | None = None,
) -> bytes:
    """Run ffmpeg writing into a temporary file and return the file's bytes: for outputs
    that need a seekable file, such as an MP3's length header."""
    with tempfile.TemporaryDirectory() as directory:
        output_path = Path(directory) / file_name
        await run_ffmpeg(
            build_arguments(output_path), timeout_seconds=timeout_seconds, input_bytes=input_bytes
        )
        return await asyncio.to_thread(output_path.read_bytes)


async def run_media_tool(
    binary: str,
    arguments: list[str],
    *,
    timeout_seconds: float,
    cwd: Path | None = None,
    input_bytes: bytes | None = None,
) -> bytes:
    """Run ffmpeg or ffprobe as an argument list, with a timeout; return stdout."""
    stdout, _ = await _run_media_tool(
        binary, arguments, timeout_seconds=timeout_seconds, cwd=cwd, input_bytes=input_bytes
    )
    return stdout


async def run_ffmpeg_for_stderr(
    arguments: list[str],
    *,
    timeout_seconds: float,
    cwd: Path | None = None,
    input_bytes: bytes | None = None,
) -> str:
    """Run ffmpeg and return what it wrote to stderr (e.g. a filter's measurement report).
    `input_bytes` is written to stdin (for `-i pipe:0`)."""
    _, stderr = await _run_media_tool(
        FFMPEG_BINARY, arguments, timeout_seconds=timeout_seconds, cwd=cwd, input_bytes=input_bytes
    )
    return stderr.decode(errors="replace")


def _prepared(arguments: list[str], cwd: Path | None) -> list[str]:
    """M49: inputs read from R2 (presigned URLs) get the network options; nothing changes
    for local files (`media/inputs.py`)."""

    def read_text(path: str) -> str | None:
        target = Path(path)
        if cwd is not None and not target.is_absolute():
            target = cwd / target
        return read_small_text(str(target))

    return network_arguments(arguments, read_text=read_text)


async def _run_media_tool(
    binary: str,
    arguments: list[str],
    *,
    timeout_seconds: float,
    cwd: Path | None,
    input_bytes: bytes | None,
) -> tuple[bytes, bytes]:
    try:
        process = await asyncio.create_subprocess_exec(
            binary,
            *_prepared(arguments, cwd),
            stdin=asyncio.subprocess.DEVNULL if input_bytes is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
    except OSError as error:
        raise FfmpegError(f"Could not start {binary}: {error}") from error
    try:
        async with asyncio.timeout(timeout_seconds):
            stdout, stderr = await process.communicate(input_bytes)
    except TimeoutError as error:
        await _kill(process)
        raise FfmpegError(f"{binary} timed out after {timeout_seconds:.0f}s") from error
    except BaseException:
        # Cancelled (e.g. the job runner shuts down): never leave the tool running.
        await _kill(process)
        raise
    if process.returncode != 0:
        raise exit_error(binary, process.returncode or 1, stderr.decode(errors="replace"))
    return stdout, stderr


def failure_reason(stderr: str) -> str:
    """The line of an ffmpeg / ffprobe stderr tail that says why it failed (pure): the first
    line that reads as an error (with `-loglevel error` that is the cause; later lines are
    its consequences), else the last line; the `[filter @ 0x...]` prefix dropped, at most
    `_MAX_REASON_CHARS`. Empty when there is nothing."""
    lines = [_LOG_PREFIX.sub("", line).strip() for line in stderr.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    reason = next((line for line in lines if _ERROR_WORDS.search(line)), lines[-1])
    return reason if len(reason) <= _MAX_REASON_CHARS else reason[: _MAX_REASON_CHARS - 1] + "…"


def exit_error(binary: str, return_code: int, stderr: str) -> FfmpegError:
    """The error of a tool that exited with `return_code`: its reason in the message (shown
    as the asset's `error_message`), the stderr tail in `details` (logged by the runner)."""
    tail = stderr.strip()[-_MAX_STDERR_CHARS:]
    reason = failure_reason(tail)
    message = f"{binary} exited with code {return_code}"
    return FfmpegError(f"{message}: {reason}" if reason else message, {"stderr": tail})


async def _kill(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()


@dataclass(frozen=True)
class FfmpegProgress:
    """One `-progress` block: frames encoded so far and output time (None if unknown)."""

    frame: int | None
    out_time_ms: int | None
    is_end: bool


class ProgressParser:
    """Turns `-progress` output lines (`key=value`) into one `FfmpegProgress` per block.

    Every block ends with `progress=continue` or `progress=end`.
    """

    def __init__(self) -> None:
        self._frame: int | None = None
        self._out_time_ms: int | None = None

    def feed(self, line: str) -> FfmpegProgress | None:
        key, separator, value = line.strip().partition("=")
        if not separator:
            return None
        if key == "frame":
            self._frame = _parse_int(value)
        elif key == "out_time_us":
            out_time_us = _parse_int(value)
            self._out_time_ms = None if out_time_us is None else max(0, out_time_us // 1000)
        elif key == "progress":
            return FfmpegProgress(self._frame, self._out_time_ms, is_end=value == "end")
        return None


def _parse_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None  # ffmpeg writes `N/A` before it knows a value


ProgressCallback = Callable[[FfmpegProgress], Awaitable[None]]


async def run_ffmpeg_with_progress(
    arguments: list[str],
    *,
    timeout_seconds: float,
    on_progress: ProgressCallback,
    cwd: Path | None = None,
) -> None:
    """Run ffmpeg (argument list, no shell) and call `on_progress` for every progress block.

    stdout (progress) and stderr are drained concurrently: reading only one of them would
    block ffmpeg as soon as the other pipe's buffer fills. Only the tail of stderr is kept,
    for the error message.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            FFMPEG_BINARY,
            *PROGRESS_ARGUMENTS,
            *_prepared(arguments, cwd),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
    except OSError as error:
        raise FfmpegError(f"Could not start {FFMPEG_BINARY}: {error}") from error
    # Both are pipes (requested above), never None.
    stdout = cast(asyncio.StreamReader, process.stdout)
    stderr = cast(asyncio.StreamReader, process.stderr)
    stderr_tail = bytearray()
    readers = [
        asyncio.create_task(_read_progress(stdout, on_progress)),
        asyncio.create_task(_read_tail(stderr, stderr_tail)),
    ]
    try:
        async with asyncio.timeout(timeout_seconds):
            await asyncio.gather(*readers)
            await process.wait()
    except TimeoutError as error:
        raise FfmpegError(f"{FFMPEG_BINARY} timed out after {timeout_seconds:.0f}s") from error
    finally:
        for reader in readers:
            reader.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        await _kill(process)
    if process.returncode != 0:
        raise exit_error(
            FFMPEG_BINARY, process.returncode or 1, stderr_tail.decode(errors="replace")
        )


async def _read_progress(stream: asyncio.StreamReader, on_progress: ProgressCallback) -> None:
    parser = ProgressParser()
    while line := await stream.readline():
        progress = parser.feed(line.decode(errors="replace"))
        if progress is not None:
            await on_progress(progress)


async def _read_tail(stream: asyncio.StreamReader, tail: bytearray) -> None:
    """Drain `stream`, keeping only its last `_STDERR_TAIL_BYTES` bytes in `tail`."""
    while chunk := await stream.read(_STDERR_CHUNK_BYTES):
        tail.extend(chunk)
        del tail[:-_STDERR_TAIL_BYTES]


# --- Render argument builders (pure) ------------------------------------------------------


def build_wav_to_mp3_arguments(output_path: Path) -> list[str]:
    """WAV on stdin -> mono MP3 (VBR ~165 kbps) in `output_path`.

    A file, never a pipe: libmp3lame writes the Xing/Info header (the frame count, encoder
    delay and padding) only on seekable output. Without it ffprobe and players guess the
    length from the first frame's bitrate, which for VBR speech can be seconds short."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "wav",
        "-i",
        "pipe:0",
        "-vn",
        "-ac",
        "1",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        str(MP3_VBR_QUALITY),
        "-f",
        "mp3",
        "-y",
        str(output_path),
    ]


def build_silent_mp3_arguments(duration_ms: int, output_path: Path) -> list[str]:
    """Silence of `duration_ms` (24 kHz mono, like Gemini TTS) as MP3 in `output_path` (a
    file for the length header, as `build_wav_to_mp3_arguments`)."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=24000:cl=mono",
        "-t",
        f"{duration_ms / 1000:.3f}",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        str(MP3_VBR_QUALITY),
        "-f",
        "mp3",
        "-y",
        str(output_path),
    ]


def clip_frame_count(audio_duration_ms: int, *, fps: int = RENDER_FPS) -> int:
    """Frames in one scene clip: the audio plus padding, rounded to whole frames."""
    clip_duration_ms = audio_duration_ms + CLIP_PADDING_MS
    return max(1, round(clip_duration_ms * fps / 1000))


def frames_to_seconds(frame_count: int, *, fps: int = RENDER_FPS) -> str:
    """Exact clip length for ffmpeg options, e.g. 159 frames at 30 fps -> `5.300000`."""
    return f"{frame_count / fps:.6f}"


def build_zoompan_filter(
    *,
    width_px: int,
    height_px: int,
    frame_count: int,
    fps: int = RENDER_FPS,
    upscale_factor: int = ZOOM_UPSCALE_FACTOR,
    max_zoom: float = MAX_ZOOM,
) -> str:
    """A slow centred zoom from 1.0 to `max_zoom` over the clip.

    zoompan rounds its crop position to whole input pixels, which makes a zoom on a
    frame-sized image visibly jitter. The image is first scaled up `upscale_factor` times,
    so the crop moves in steps of 1/`upscale_factor` output pixel; zoompan then scales the
    crop straight to the output size (zooming at the upscaled size and scaling down after
    gives the same smoothness but is about 30x slower).
    """
    upscaled_width_px = width_px * upscale_factor
    upscaled_height_px = height_px * upscale_factor
    zoom_step = (max_zoom - 1) / max(1, frame_count - 1)
    return (
        f"scale={upscaled_width_px}:{upscaled_height_px}:force_original_aspect_ratio=increase,"
        f"crop={upscaled_width_px}:{upscaled_height_px},setsar=1,"
        f"zoompan=z='1+{zoom_step:.8f}*on'"
        ":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frame_count}:s={width_px}x{height_px}:fps={fps},"
        "format=yuv420p"
    )


CameraMotion = Literal["zoom_in", "pan_right", "zoom_out", "pan_left"]
# Scenes take turns, so a run of camera clips does not repeat one move.
CAMERA_MOTIONS: tuple[CameraMotion, ...] = ("zoom_in", "pan_right", "zoom_out", "pan_left")
# A pan crops this much into the image so it has room to travel sideways.
PAN_ZOOM = 1.12


def camera_motion_for(position: int) -> CameraMotion:
    """The camera move of the scene at `position` (0-based)."""
    return CAMERA_MOTIONS[position % len(CAMERA_MOTIONS)]


def build_camera_motion_filter(
    *,
    width_px: int,
    height_px: int,
    frame_count: int,
    motion: CameraMotion,
    fps: int = RENDER_FPS,
    upscale_factor: int = ZOOM_UPSCALE_FACTOR,
    max_zoom: float = MAX_ZOOM,
) -> str:
    """A slow camera move over a still (budget mode): a centred zoom in or out, or a pan
    across the image. Upscaled first for smooth sub-pixel motion, like the zoom filter."""
    upscaled_width_px = width_px * upscale_factor
    upscaled_height_px = height_px * upscale_factor
    last_frame = max(1, frame_count - 1)
    step = (max_zoom - 1) / last_frame
    centre_y = "ih/2-(ih/zoom/2)"
    if motion == "zoom_in":
        zoom, x = f"1+{step:.8f}*on", "iw/2-(iw/zoom/2)"
    elif motion == "zoom_out":
        zoom, x = f"{max_zoom}-{step:.8f}*on", "iw/2-(iw/zoom/2)"
    else:
        progress = f"on/{last_frame}" if motion == "pan_right" else f"(1-on/{last_frame})"
        zoom, x = f"{PAN_ZOOM}", f"(iw-iw/zoom)*{progress}"
    return (
        f"scale={upscaled_width_px}:{upscaled_height_px}:force_original_aspect_ratio=increase,"
        f"crop={upscaled_width_px}:{upscaled_height_px},setsar=1,"
        f"zoompan=z='{zoom}':x='{x}':y='{centre_y}'"
        f":d={frame_count}:s={width_px}x{height_px}:fps={fps},"
        "format=yuv420p"
    )


def build_camera_clip_arguments(
    *,
    image_path: MediaInput,
    output_path: Path,
    width_px: int,
    height_px: int,
    frame_count: int,
    motion: CameraMotion,
) -> list[str]:
    """A silent MP4 clip of `frame_count` frames: the camera move over the image."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(image_path),
        "-vf",
        build_camera_motion_filter(
            width_px=width_px, height_px=height_px, frame_count=frame_count, motion=motion
        ),
        "-frames:v",
        str(frame_count),
        "-an",
        *H264_ARGUMENTS,
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ]


def build_import_clip_arguments(
    *, input_path: MediaInput, output_path: Path, width_px: int, height_px: int
) -> list[str]:
    """An uploaded video as a clip: video only, fitted into the clip size (black bars when the
    shape differs), 30 fps, H.264."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"scale={width_px}:{height_px}:force_original_aspect_ratio=decrease,"
        f"pad={width_px}:{height_px}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={RENDER_FPS},setsar=1,format=yuv420p",
        *H264_ARGUMENTS,
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ]


def build_short_arguments(
    *,
    render_path: MediaInput,
    output_path: Path,
    ranges_ms: list[tuple[int, int]],
    width_px: int,
    height_px: int,
    framing: Literal["blur", "crop"],
    captions_file_name: str | None,
    end_card_path: MediaInput | None = None,
) -> list[str]:
    """A vertical short from parts of a render: each range cut (video and sound), joined,
    then fitted over a blurred copy of itself (`blur`) or cropped to the centre (`crop`),
    with word captions burned in. `captions_file_name` is a bare file name in the cwd.

    M45: with `end_card_path` (an end card at the short's size) the sound fades out before
    it and the card follows the captioned cut."""
    if captions_file_name is not None and not _SAFE_FILE_NAME.fullmatch(captions_file_name):
        raise ValueError(f"Unsafe captions file name: {captions_file_name!r}")
    parts: list[str] = []
    joined = ""
    for index, (start_ms, end_ms) in enumerate(ranges_ms):
        start, end = f"{start_ms / 1000:.3f}", f"{end_ms / 1000:.3f}"
        parts.append(f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{index}]")
        parts.append(f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{index}]")
        joined += f"[v{index}][a{index}]"
    parts.append(f"{joined}concat=n={len(ranges_ms)}:v=1:a=1[cut][sound]")
    size = f"{width_px}:{height_px}"
    if framing == "blur":
        parts.append(
            "[cut]split=2[back][front];"
            f"[back]scale={size}:force_original_aspect_ratio=increase,crop={size},"
            "boxblur=24:4[blurred];"
            f"[front]scale={size}:force_original_aspect_ratio=decrease[fitted];"
            "[blurred][fitted]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[framed]"
        )
    else:
        parts.append(
            f"[cut]scale={size}:force_original_aspect_ratio=increase,crop={size},"
            "setsar=1,format=yuv420p[framed]"
        )
    video = "[framed]"
    if captions_file_name is not None:
        parts.append(f"[framed]subtitles={captions_file_name}[captioned]")
        video = "[captioned]"
    sound = "[sound]"
    card_inputs: list[str] = []
    if end_card_path is not None:
        cut_ms = sum(end_ms - start_ms for start_ms, end_ms in ranges_ms)
        audio_format = (
            f"aresample={AUDIO_SAMPLE_RATE_HZ},aformat=sample_fmts=fltp:channel_layouts=stereo"
        )
        card_inputs = ["-i", str(end_card_path)]
        parts.append(f"{video}fps={RENDER_FPS},setsar=1[shot]")
        parts.append(f"[sound]{audio_format},{fade_out_filter(cut_ms)}[faded]")
        parts.append(f"[1:v]fps={RENDER_FPS},setsar=1,format=yuv420p[cardv]")
        parts.append(f"[1:a]{audio_format}[carda]")
        parts.append("[shot][faded][cardv][carda]concat=n=2:v=1:a=1[withcard][withsound]")
        video, sound = "[withcard]", "[withsound]"
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(render_path),
        *card_inputs,
        "-filter_complex",
        ";".join(parts),
        "-map",
        video,
        "-map",
        sound,
        *H264_ARGUMENTS,
        "-r",
        str(RENDER_FPS),
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        str(AUDIO_SAMPLE_RATE_HZ),
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ]


def build_placeholder_video_arguments(
    *, width_px: int, height_px: int, duration_ms: int, fps: int = PLACEHOLDER_VIDEO_FPS
) -> list[str]:
    """A slow zoom on the image read from stdin, `duration_ms` rounded up to whole frames,
    as an MP4 on stdout (fragmented, so it can be written to a pipe), with a quiet,
    deterministic brown noise as its sound, standing in for a clip's generated ambience.
    The placeholder video provider's whole "model"."""
    frame_count = max(1, math.ceil(duration_ms * fps / 1000))
    duration_seconds = f"{frame_count / fps:g}"
    video_filter = build_zoompan_filter(
        width_px=width_px,
        height_px=height_px,
        frame_count=frame_count,
        fps=fps,
        upscale_factor=2,
    )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "image2pipe",
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        PLACEHOLDER_AMBIENCE_SOURCE.format(seconds=duration_seconds),
        "-vf",
        video_filter,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-frames:v",
        str(frame_count),
        "-t",
        str(duration_seconds),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "frag_keyframe+empty_moov",
        "-f",
        "mp4",
        "pipe:1",
    ]


def build_placeholder_ambience_arguments(*, duration_ms: int) -> list[str]:
    """M31: the placeholder foley "model": the same quiet, deterministic brown noise as the
    placeholder clips' sound, `duration_ms` long, as FLAC on stdout."""
    seconds = f"{max(1, duration_ms) / 1000:.3f}"
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        PLACEHOLDER_AMBIENCE_SOURCE.format(seconds=seconds),
        "-ac",
        "2",
        "-c:a",
        "flac",
        "-f",
        "flac",
        "pipe:1",
    ]


def build_last_frame_arguments(*, video_path: MediaInput, output_path: Path) -> list[str]:
    """The last frame of a video as a PNG: the first frame of the next segment. Every
    decoded frame of the last second overwrites the output, so the last one stays."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-sseof",
        "-1",
        "-i",
        str(video_path),
        "-an",
        "-update",
        "1",
        "-f",
        "image2",
        str(output_path),
    ]


def build_join_segments_arguments(*, concat_list_path: Path, output_path: Path) -> list[str]:
    """Join a clip's segments into one video-only MP4 (the generated sound is kept apart,
    see `build_ambience_arguments`). Re-encoded once, so segments with slightly different
    parameters join cleanly."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        "-an",
        *H264_ARGUMENTS,
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def build_trim_clip_arguments(
    *, video_path: MediaInput, output_path: Path, duration_ms: int, is_audio: bool = False
) -> list[str]:
    """M37 "Use the clean part": the first `duration_ms` of a clip (video only, re-encoded
    so the cut is frame-exact) or, `is_audio`, of its ambience (AAC)."""
    codec = ["-vn", "-c:a", "aac", "-b:a", "192k"] if is_audio else ["-an", *H264_ARGUMENTS]
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video_path),
        "-t",
        f"{duration_ms / 1000:.3f}",
        *codec,
        *([] if is_audio else ["-movflags", "+faststart"]),
        str(output_path),
    ]


@dataclass(frozen=True)
class AmbienceSegment:
    """One downloaded segment of a clip: its file, video length, and whether it has sound.
    `is_looped` (M31b): the sound is a seamless loop, repeated to fill a longer segment."""

    path: MediaInput
    duration_ms: int
    has_audio: bool
    is_looped: bool = False


def build_ambience_arguments(
    *,
    segments: list[AmbienceSegment],
    output_path: Path,
    loudness_filter: str | None = None,
) -> list[str]:
    """A clip's generated sound as one AAC file (`.m4a`), timed like the joined video: each
    segment's sound padded or cut to that segment's video length (a segment without sound
    becomes silence), then joined in order. `loudness_filter` (pass 2 of
    `media/loudness.py`) is applied to the joined sound, before its single encode."""
    inputs, graph = _ambience_graph(segments, loudness_filter)
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-c:a",
        "aac",
        "-b:a",
        AMBIENCE_BITRATE,
        "-ar",
        str(AUDIO_SAMPLE_RATE_HZ),
        str(output_path),
    ]


def build_ambience_loudness_arguments(
    *, segments: list[AmbienceSegment], measure_filter: str
) -> list[str]:
    """Loudness pass 1 of a clip's sound: the very sound `build_ambience_arguments` stores,
    measured (`measure_filter` from `media/loudness.py`); the report goes to stderr,
    nothing is written."""
    inputs, graph = _ambience_graph(segments, measure_filter)
    return [
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        *inputs,
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-f",
        "null",
        "-",
    ]


def _ambience_graph(
    segments: list[AmbienceSegment], last_filter: str | None
) -> tuple[list[str], str]:
    """The inputs and the filter graph of a clip's sound, ending in `[out]`."""
    if not any(segment.has_audio for segment in segments):
        raise ValueError("No segment has sound.")
    inputs: list[str] = []
    filters: list[str] = []
    input_index = 0
    for index, segment in enumerate(segments):
        length = f"{segment.duration_ms / 1000:.3f}"
        if segment.has_audio:
            if segment.is_looped:
                inputs += ["-stream_loop", "-1"]
            inputs += ["-i", str(segment.path)]
            filters.append(
                f"[{input_index}:a:0]aresample={AUDIO_SAMPLE_RATE_HZ},"
                "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"apad=whole_dur={length},atrim=end={length},asetpts=N/SR/TB[a{index}]"
            )
            input_index += 1
        else:
            filters.append(
                f"anullsrc=r={AUDIO_SAMPLE_RATE_HZ}:cl=stereo,atrim=end={length},"
                f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]"
            )
    joined = "".join(f"[a{index}]" for index in range(len(segments)))
    last = f",{last_filter}" if last_filter else ""
    filters.append(f"{joined}concat=n={len(segments)}:v=0:a=1{last}[out]")
    return inputs, ";".join(filters)


def clip_speed_factor(clip_duration_ms: int, scene_ms: int) -> float:
    """How much a clip is slowed down to fill a scene (1.0: not at all; a longer clip is
    trimmed instead)."""
    if clip_duration_ms <= 0:
        raise ValueError("A clip has a positive duration.")
    return max(1.0, scene_ms / clip_duration_ms)


def build_scene_from_clip_arguments(
    *,
    clip_path: MediaInput,
    clip_duration_ms: int,
    audio_path: MediaInput,
    output_path: Path,
    audio_duration_ms: int,
    width_px: int,
    height_px: int,
    ambience_path: MediaInput | None = None,
    ambience_volume: str | None = None,
    fps: int = RENDER_FPS,
    is_speed_fixed: bool = False,
) -> list[str]:
    """One scene of the render from its animated clip, with the scene audio.

    A lip-sync clip (M25, `is_speed_fixed`) is never slowed down: its lips follow the
    speech at 1.0x (it is made at least as long as the scene).

    The clip is scaled to the render size, slowed down (`setpts`) if it is shorter than the
    scene, converted to `fps`, and cut to exactly the scene length (audio + padding, whole
    frames); the clip file's own audio is never used. As with stills, each scene carries its
    own PCM audio of exactly its length: the mono voiceover on both channels at full level.

    With `ambience_path` (the clip's generated sound, kept for this scene), the ambience is
    stretched like the video (`atempo`, pitch kept), cut or padded to the scene length, set
    to `ambience_volume` (the gain curve of `media/ambience.py`, an expression of `t`), and
    mixed under the speech.
    """
    frame_count = clip_frame_count(audio_duration_ms, fps=fps)
    clip_seconds = frames_to_seconds(frame_count, fps=fps)
    factor = (
        1.0 if is_speed_fixed else clip_speed_factor(clip_duration_ms, frame_count * 1000 // fps)
    )
    video_filter = (
        f"scale={width_px}:{height_px}:force_original_aspect_ratio=increase,"
        f"crop={width_px}:{height_px},setsar=1,setpts={factor:.6f}*(PTS-STARTPTS),"
        f"fps={fps},tpad=stop_mode=clone:stop_duration=1,format=yuv420p"
    )
    audio_filter = (
        f"aresample={AUDIO_SAMPLE_RATE_HZ},aformat=sample_fmts=s16,{SPEECH_TO_STEREO},"
        f"apad=whole_dur={clip_seconds},atrim=end={clip_seconds},asetpts=N/SR/TB"
    )
    graph = f"[0:v]{video_filter}[v];[1:a]{audio_filter}[a]"
    ambience_inputs: list[str] = []
    if ambience_path is not None:
        if ambience_volume is None:
            raise ValueError("An ambience needs its volume curve.")
        ambience_inputs = ["-i", str(ambience_path)]
        tempo = max(MIN_ATEMPO, 1 / factor)
        ambience_filter = (
            f"aresample={AUDIO_SAMPLE_RATE_HZ},"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atempo={tempo:.6f},apad=whole_dur={clip_seconds},atrim=end={clip_seconds},"
            f"asetpts=N/SR/TB,volume='{ambience_volume}':eval=frame"
        )
        graph = (
            f"[0:v]{video_filter}[v];[1:a]{audio_filter}[speech];[2:a]{ambience_filter}[amb];"
            "[speech][amb]amix=inputs=2:duration=first:normalize=0,"
            "aformat=sample_fmts=s16:channel_layouts=stereo[a]"
        )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(clip_path),
        "-i",
        str(audio_path),
        *ambience_inputs,
        "-filter_complex",
        graph,
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-frames:v",
        str(frame_count),
        *H264_ARGUMENTS,
        "-r",
        str(fps),
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def build_dialogue_audio_arguments(
    *,
    line_audio_paths: Sequence[MediaInput],
    segment_lengths_ms: list[tuple[int, int]],
    output_path: Path,
) -> list[str]:
    """Join a scene's line audio into one mono PCM WAV, with silence between lines.

    `segment_lengths_ms[i]` is `(duration_ms, gap_ms)` of line i: its audio is trimmed or
    padded to exactly `duration_ms` and followed by `gap_ms` of silence, so the result is
    exactly as long as the planned dialogue (see `media/dialogue.py`).
    """
    if not line_audio_paths or len(line_audio_paths) != len(segment_lengths_ms):
        raise ValueError("Every line needs an audio file and its segment lengths.")
    inputs: list[str] = []
    filters: list[str] = []
    for index, (path, (duration_ms, gap_ms)) in enumerate(
        zip(line_audio_paths, segment_lengths_ms, strict=True)
    ):
        inputs += ["-i", str(path)]
        duration_seconds = f"{duration_ms / 1000:.3f}"
        length_seconds = f"{(duration_ms + gap_ms) / 1000:.3f}"
        filters.append(
            f"[{index}:a]aresample={AUDIO_SAMPLE_RATE_HZ},"
            # Mono, like the line audio: the scene upmixes it (SPEECH_TO_STEREO).
            "aformat=sample_fmts=s16:channel_layouts=mono,"
            f"atrim=end={duration_seconds},apad=whole_dur={length_seconds},"
            f"asetpts=N/SR/TB[a{index}]"
        )
    joined = "".join(f"[a{index}]" for index in range(len(line_audio_paths)))
    filters.append(f"{joined}concat=n={len(line_audio_paths)}:v=0:a=1[out]")
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[out]",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def build_concat_list(clip_paths: Sequence[MediaInput]) -> str:
    """Contents of a concat demuxer list file, with each path quoted and escaped."""
    lines = []
    for clip_path in clip_paths:
        escaped = str(clip_path).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    return "\n".join(lines) + "\n"


def fade_out_filter(end_ms: int) -> str:
    """An audio filter fading the mix to silence over `END_FADE_MS` up to `end_ms` (where
    the end card starts); everything after it stays silent (M45)."""
    start_ms = max(0, end_ms - END_FADE_MS)
    return f"afade=t=out:st={start_ms / 1000:.3f}:d={END_FADE_MS / 1000:.3f}"


def _with_fade(audio_filter: str, fade_out_end_ms: int | None) -> str:
    if fade_out_end_ms is None:
        return audio_filter
    return f"{audio_filter},{fade_out_filter(fade_out_end_ms)}"


def _mix_bed(
    bed_path: MediaInput | None, bed_delay_ms: int, audio_filter: str
) -> tuple[list[str], list[str]]:
    """The inputs and audio mapping of the final mix: the joined scene audio through
    `audio_filter`, with the music bed (if any) under it from `bed_delay_ms` on (after the
    intro)."""
    if bed_path is None:
        return [], ["-map", "0:a:0", "-af", audio_filter]
    delay = max(0, bed_delay_ms)
    graph = (
        f"[1:a:0]adelay={delay}|{delay},apad[bed];"
        f"[0:a:0][bed]amix=inputs=2:duration=first:normalize=0,{audio_filter}[a]"
    )
    return ["-i", str(bed_path)], ["-filter_complex", graph, "-map", "[a]"]


def build_concat_loudness_arguments(
    *,
    concat_list_path: Path,
    measure_filter: str,
    bed_path: MediaInput | None = None,
    bed_delay_ms: int = 0,
) -> list[str]:
    """Loudness pass 1 of the render: measure the joined audio, music bed included
    (`measure_filter` from `media/loudness.py`); the report goes to stderr, nothing is
    written."""
    bed_inputs, audio_mapping = _mix_bed(bed_path, bed_delay_ms, measure_filter)
    return [
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        *bed_inputs,
        *audio_mapping,
        "-f",
        "null",
        "-",
    ]


def build_final_render_arguments(
    *,
    concat_list_path: Path,
    output_path: Path,
    audio_filter: str,
    subtitle_file_name: str | None = None,
    bed_path: MediaInput | None = None,
    bed_delay_ms: int = 0,
    fade_out_end_ms: int | None = None,
) -> list[str]:
    """Join the scene clips (and the intro and outro) into the final MP4 (H.264 + AAC,
    faststart); the music bed, if any, is mixed under the audio from `bed_delay_ms` on, and
    the mix goes through `audio_filter` (loudness pass 2, see `media/loudness.py`).

    M45: with `fade_out_end_ms` (the end card's start; the card is the concat list's last
    entry) the mix fades to silence over `END_FADE_MS` before it.

    Without subtitles the already-encoded video is copied. With subtitles the video is
    re-encoded to burn them in; `subtitle_file_name` is a bare file name, resolved against
    the working directory ffmpeg runs in, so it needs no filtergraph path escaping.
    """
    if subtitle_file_name is not None and not _SAFE_FILE_NAME.fullmatch(subtitle_file_name):
        raise ValueError(f"Unsafe subtitle file name: {subtitle_file_name!r}")
    video_arguments = (
        ["-vf", f"subtitles={subtitle_file_name}", *H264_ARGUMENTS]
        if subtitle_file_name is not None
        else ["-c:v", "copy"]
    )
    bed_inputs, audio_mapping = _mix_bed(
        bed_path, bed_delay_ms, _with_fade(audio_filter, fade_out_end_ms)
    )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        *bed_inputs,
        "-map",
        "0:v:0",
        *audio_mapping,
        *video_arguments,
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        str(AUDIO_SAMPLE_RATE_HZ),
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def _trim(end_ms: int | None, *, is_audio: bool) -> str:
    """M45: a part cut at `end_ms` (an episode render without its own end card)."""
    if end_ms is None:
        return ""
    prefix = "a" if is_audio else ""
    return f"{prefix}trim=end={end_ms / 1000:.3f},{prefix}setpts=PTS-STARTPTS,"


def _compilation_audio_chain(index: int, end_ms: int | None = None) -> str:
    return (
        f"[{index}:a:0]{_trim(end_ms, is_audio=True)}aresample={AUDIO_SAMPLE_RATE_HZ},"
        f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]"
    )


def _part_ends(
    part_paths: Sequence[MediaInput], part_end_ms: list[int | None] | None
) -> list[int | None]:
    if part_end_ms is None:
        return [None] * len(part_paths)
    if len(part_end_ms) != len(part_paths):
        raise ValueError("Every part needs its end (or None).")
    return part_end_ms


def _inputs(part_paths: Sequence[MediaInput]) -> list[str]:
    if not part_paths:
        raise ValueError("A compilation needs at least one part.")
    return [argument for path in part_paths for argument in ("-i", str(path))]


def build_compilation_loudness_arguments(
    *,
    part_paths: Sequence[MediaInput],
    measure_filter: str,
    part_end_ms: list[int | None] | None = None,
) -> list[str]:
    """Loudness pass 1 of a compilation: measure its joined audio (every part in order,
    cut at `part_end_ms` like `build_compilation_arguments` cuts it); the report goes to
    stderr."""
    inputs = _inputs(part_paths)
    ends = _part_ends(part_paths, part_end_ms)
    filters = [_compilation_audio_chain(index, ends[index]) for index in range(len(part_paths))]
    joined = "".join(f"[a{index}]" for index in range(len(part_paths)))
    filters.append(f"{joined}concat=n={len(part_paths)}:v=0:a=1,{measure_filter}[a]")
    return [
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[a]",
        "-f",
        "null",
        "-",
    ]


def build_compilation_arguments(
    *,
    part_paths: Sequence[MediaInput],
    output_path: Path,
    width_px: int,
    height_px: int,
    audio_filter: str,
    fps: int = RENDER_FPS,
    part_end_ms: list[int | None] | None = None,
    fade_out_end_ms: int | None = None,
) -> list[str]:
    """Join episode renders and title cards into one MP4 with the concat filter.

    Every part is brought to one format first (the render size, letterboxed if a part has
    another size, `fps`, 48 kHz stereo), so parts rendered at another resolution join
    cleanly. The joined audio goes through `audio_filter` (loudness pass 2).

    M45: a part with an end in `part_end_ms` is cut there (an episode render's own end card
    left out); with `fade_out_end_ms` (the compilation's end card, its last part) the mix
    fades to silence before it.
    """
    inputs = _inputs(part_paths)
    ends = _part_ends(part_paths, part_end_ms)
    filters: list[str] = []
    for index in range(len(part_paths)):
        filters.append(
            f"[{index}:v:0]{_trim(ends[index], is_audio=False)}"
            f"scale={width_px}:{height_px}:force_original_aspect_ratio=decrease,"
            f"pad={width_px}:{height_px}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
            f"format=yuv420p[v{index}]"
        )
        filters.append(_compilation_audio_chain(index, ends[index]))
    joined = "".join(f"[v{index}][a{index}]" for index in range(len(part_paths)))
    filters.append(f"{joined}concat=n={len(part_paths)}:v=1:a=1[v][joined]")
    filters.append(f"[joined]{_with_fade(audio_filter, fade_out_end_ms)}[a]")
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        *H264_ARGUMENTS,
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        str(AUDIO_SAMPLE_RATE_HZ),
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def build_placeholder_music_arguments(
    *, frequencies_hz: tuple[float, ...], duration_seconds: int
) -> list[str]:
    """The placeholder music provider's whole "model": a soft chord (one sine per
    frequency) with a slow tremolo, as a stereo MP3 on stdout. Deterministic."""
    if not frequencies_hz:
        raise ValueError("A chord needs at least one note.")
    inputs: list[str] = []
    for frequency in frequencies_hz:
        inputs += ["-f", "lavfi", "-i", f"sine=frequency={frequency:g}:duration={duration_seconds}"]
    notes = "".join(f"[{index}:a]" for index in range(len(frequencies_hz)))
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        f"{notes}amix=inputs={len(frequencies_hz)}:normalize=1,"
        "tremolo=f=0.5:d=0.4,volume=0.6,aformat=channel_layouts=stereo[out]",
        "-map",
        "[out]",
        "-ar",
        "44100",
        "-codec:a",
        "libmp3lame",
        # Constant bit rate: an MP3 written to a pipe has no VBR header, and its length
        # would be misread.
        "-b:a",
        "128k",
        "-f",
        "mp3",
        "pipe:1",
    ]


# M29: character photos. EXIF orientation (1 to 8) as explicit filters, applied with
# `-noautorotate`, so the result never depends on whether this ffmpeg build rotates JPEGs.
_ORIENTATION_FILTERS: dict[int, list[str]] = {
    1: [],
    2: ["hflip"],
    3: ["hflip", "vflip"],
    4: ["vflip"],
    5: ["transpose=0"],
    6: ["transpose=1"],
    7: ["transpose=3"],
    8: ["transpose=2"],
}
PHOTO_REFERENCE_MAX_PX = 2048


def build_photo_arguments(*, orientation: int, frame: tuple[int, int] | None = None) -> list[str]:
    """A photo (stdin) upright as a JPEG on stdout, without metadata.

    Without `frame`: scaled down (never up) to at most `PHOTO_REFERENCE_MAX_PX` on its
    longer side, a reference for the image model. With `frame` (width, height): scaled to
    fit inside it and padded with white, never cropped, a main design as is.
    """
    filters = list(_ORIENTATION_FILTERS.get(orientation, []))
    if frame is None:
        limit = PHOTO_REFERENCE_MAX_PX
        filters.append(
            f"scale='min({limit},iw)':'min({limit},ih)':force_original_aspect_ratio=decrease"
        )
    else:
        width, height = frame
        filters += [
            f"scale={width}:{height}:force_original_aspect_ratio=decrease",
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white",
        ]
    filters += ["format=yuvj444p"]
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-noautorotate",
        "-i",
        "pipe:0",
        "-vf",
        ",".join(filters),
        "-frames:v",
        "1",
        "-map_metadata",
        "-1",
        "-q:v",
        "2",
        "-f",
        "image2pipe",
        "-c:v",
        "mjpeg",
        "pipe:1",
    ]
