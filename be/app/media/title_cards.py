"""Compilation title cards (CLAUDE.md §8 "Export"): the text and the ffmpeg arguments that
draw one card (pure functions).

Each line of the card goes to ffmpeg in a file of its own (`textfile=` with
`expansion=none`), never inside the filtergraph, so titles need no escaping whatever
characters they hold; one `drawtext` per line centres every line separately.
"""

import asyncio
import logging
import re
import textwrap
from pathlib import Path

from app.errors import FfmpegError
from app.media.ffmpeg import (
    AUDIO_SAMPLE_RATE_HZ,
    H264_ARGUMENTS,
    RENDER_FPS,
    has_ffmpeg_filter,
    run_ffmpeg,
)
from app.media.inputs import MediaInput

logger = logging.getLogger(__name__)

TITLE_CARD_TIMEOUT_SECONDS = 60.0

# "{Episode word} {n}: {title}" by the primary subtag of the series language.
EPISODE_WORDS: dict[str, str] = {
    "en": "Episode",
    "az": "Epizod",
    "ru": "Эпизод",
    "tr": "Bölüm",
}
DEFAULT_EPISODE_WORD = EPISODE_WORDS["en"]
# Title lines are wrapped at about this many characters, so a long title stays on the card.
LINE_WIDTH_CHARS = 28
# Line height as a multiple of the font size.
LINE_HEIGHT_FACTOR = 1.35
# The card is darkened over its background so white text stays readable.
BACKGROUND_DARKEN = "black@0.45"
BLUR_RADIUS_DIVISOR = 40
PLAIN_BACKGROUND_COLOR = "0x111827"
_SAFE_FILE_NAME = re.compile(r"[A-Za-z0-9_.-]+")


def episode_word(language: str) -> str:
    """`az-AZ` -> `Epizod`; unknown languages get English."""
    primary = language.split("-", 1)[0].strip().lower()
    return EPISODE_WORDS.get(primary, DEFAULT_EPISODE_WORD)


def title_card_lines(language: str, number: int, title: str) -> list[str]:
    """`Epizod 3: Quzu və canavar` (`number`: the episode's number in the series), wrapped
    onto lines of about `LINE_WIDTH_CHARS`."""
    text = f"{episode_word(language)} {number}: {' '.join(title.split())}".strip()
    return textwrap.wrap(text, LINE_WIDTH_CHARS) or [text]


def title_card_line_file_names(line_count: int) -> list[str]:
    """The text file of each line, in the card's working directory."""
    return [f"line-{index}.txt" for index in range(line_count)]


def build_title_card_arguments(
    *,
    width_px: int,
    height_px: int,
    duration_seconds: float,
    output_path: Path,
    background_path: MediaInput | None,
    text_file_names: list[str],
    music_path: MediaInput | None = None,
    fade_out_ms: int = 0,
    fps: int = RENDER_FPS,
) -> list[str]:
    """One title card of `duration_seconds` at the render size (H.264, PCM stereo): silent,
    or with `music_path` (an episode's intro or outro) cut to the card's length and faded
    out over its last `fade_out_ms`.

    The background is `background_path` scaled to cover the frame, blurred, and darkened, or
    a plain dark colour. `text_file_names` hold one line each, bare file names in the
    working directory ffmpeg runs in (no filtergraph escaping needed); every line is
    centred on its own, and the block of lines is centred vertically. No names: no text
    (an ffmpeg build without `drawtext`).
    """
    for name in text_file_names:
        if not _SAFE_FILE_NAME.fullmatch(name):
            raise ValueError(f"Unsafe text file name: {name!r}")
    duration = f"{duration_seconds:.6f}".rstrip("0").rstrip(".")
    if background_path is not None:
        blur_radius = max(2, min(width_px, height_px) // BLUR_RADIUS_DIVISOR)
        video_input = ["-loop", "1", "-framerate", str(fps), "-i", str(background_path)]
        filters = [
            f"scale={width_px}:{height_px}:force_original_aspect_ratio=increase",
            f"crop={width_px}:{height_px}",
            "setsar=1",
            f"boxblur={blur_radius}:2",
            f"drawbox=x=0:y=0:w=iw:h=ih:color={BACKGROUND_DARKEN}:t=fill",
        ]
    else:
        video_input = [
            "-f",
            "lavfi",
            "-i",
            f"color=c={PLAIN_BACKGROUND_COLOR}:s={width_px}x{height_px}:r={fps}",
        ]
        filters = ["setsar=1"]
    font_size_px = max(12, min(width_px, height_px) // 12)
    line_height_px = round(font_size_px * LINE_HEIGHT_FACTOR)
    block_height_px = line_height_px * len(text_file_names)
    for index, name in enumerate(text_file_names):
        # `y_align=font`: y is the top of the font's line box, so every line shares one
        # baseline grid whatever letters it holds.
        filters.append(
            f"drawtext=textfile={name}:expansion=none:fontcolor=white"
            f":fontsize={font_size_px}:y_align=font"
            f":x=(w-text_w)/2:y=(h-{block_height_px})/2+{index * line_height_px}"
        )
    filters += [f"fps={fps}", "format=yuv420p"]
    audio_format = (
        f"aresample={AUDIO_SAMPLE_RATE_HZ},aformat=sample_fmts=s16:channel_layouts=stereo"
    )
    if music_path is None:
        audio_input = ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_SAMPLE_RATE_HZ}:cl=stereo"]
        audio_graph = f"[1:a]{audio_format}[a]"
    else:
        fade_seconds = min(fade_out_ms / 1000, duration_seconds)
        fade = (
            f",afade=t=out:st={duration_seconds - fade_seconds:.3f}:d={fade_seconds:.3f}"
            if fade_seconds > 0
            else ""
        )
        audio_input = ["-i", str(music_path)]
        audio_graph = (
            f"[1:a:0]{audio_format},atrim=end={duration},asetpts=N/SR/TB{fade},"
            f"apad=whole_dur={duration}[a]"
        )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *video_input,
        *audio_input,
        "-filter_complex",
        f"[0:v]{','.join(filters)}[v];{audio_graph}",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-t",
        duration,
        *H264_ARGUMENTS,
        "-r",
        str(fps),
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def wrap_card_text(text: str) -> list[str]:
    """Any card text wrapped like a title (e.g. the series title on an intro card)."""
    cleaned = " ".join(text.split())
    return textwrap.wrap(cleaned, LINE_WIDTH_CHARS) or [cleaned]


async def draw_title_card(
    *,
    lines: list[str],
    card_dir: Path,
    width_px: int,
    height_px: int,
    duration_seconds: float,
    background_path: MediaInput | None,
    music_path: MediaInput | None = None,
    fade_out_ms: int = 0,
) -> Path:
    """Draw one card into `card_dir` (its line files and `card.mkv`) and return its path.
    Without `drawtext` (or when drawing text fails) the background alone, with a warning."""
    await asyncio.to_thread(card_dir.mkdir, parents=True, exist_ok=True)
    file_names = title_card_line_file_names(len(lines))
    for name, line in zip(file_names, lines, strict=True):
        await asyncio.to_thread((card_dir / name).write_text, line, encoding="utf-8")
    output_path = card_dir / "card.mkv"

    def arguments(text_file_names: list[str]) -> list[str]:
        return build_title_card_arguments(
            width_px=width_px,
            height_px=height_px,
            duration_seconds=duration_seconds,
            output_path=output_path,
            background_path=background_path,
            text_file_names=text_file_names,
            music_path=music_path,
            fade_out_ms=fade_out_ms,
        )

    if await asyncio.to_thread(has_ffmpeg_filter, "drawtext"):
        try:
            await run_ffmpeg(
                arguments(file_names), timeout_seconds=TITLE_CARD_TIMEOUT_SECONDS, cwd=card_dir
            )
            return output_path
        except FfmpegError as error:
            logger.warning("Title card text failed, using the background only: %s", error)
    else:
        logger.warning("ffmpeg has no 'drawtext' filter; title cards without text")
    await run_ffmpeg(arguments([]), timeout_seconds=TITLE_CARD_TIMEOUT_SECONDS, cwd=card_dir)
    return output_path
