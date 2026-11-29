"""Free, offline ImageProvider for development: draws a placeholder frame with local ffmpeg.

The image is a gradient (or solid colour, if the ffmpeg build lacks `gradients`) in the
requested aspect ratio, with the scene number and a short part of the prompt on it. When the
build lacks `drawtext`, or drawing text fails (e.g. no usable font), the background alone is
returned instead of failing.
"""

import asyncio
import logging
import re
import textwrap
import zlib
from collections.abc import Sequence

from app.errors import FfmpegError, ProviderPermanentError
from app.media.ffmpeg import RENDER_SIZES_PX, has_ffmpeg_filter, run_ffmpeg
from app.providers.base import AspectRatio, GeneratedImage

logger = logging.getLogger(__name__)

PLACEHOLDER_MIME_TYPE = "image/png"
PLACEHOLDER_TIMEOUT_SECONDS = 30.0
# Drawn at the render resolution, so the render never scales placeholders.
PLACEHOLDER_SIZES_PX: dict[AspectRatio, tuple[int, int]] = RENDER_SIZES_PX
PROMPT_EXCERPT_CHARS = 90
_LINE_WIDTH_CHARS = 36
_PALETTE = (
    ("0x1e3a8a", "0x7c3aed"),
    ("0x065f46", "0x0ea5e9"),
    ("0x7c2d12", "0xdb2777"),
    ("0x334155", "0x0f766e"),
    ("0x4c1d95", "0xbe123c"),
    ("0x14532d", "0xca8a04"),
)
# Anything outside this set is dropped, so the text never needs filtergraph escaping
# (quotes, colons, commas, backslashes, and drawtext's `%{...}` expansion).
_UNSAFE_TEXT_CHARACTERS = re.compile(r"[^\w .\-]")


def sanitize_text(text: str) -> str:
    return " ".join(_UNSAFE_TEXT_CHARACTERS.sub(" ", text).split())


def prompt_excerpt(prompt: str) -> str:
    """The first words of the prompt, safe for drawtext and wrapped onto a few lines."""
    shortened = textwrap.shorten(sanitize_text(prompt), PROMPT_EXCERPT_CHARS, placeholder=" ...")
    return "\n".join(textwrap.wrap(shortened, _LINE_WIDTH_CHARS))


def placeholder_colors(scene_number: int | None, prompt: str) -> tuple[str, str]:
    """Stable colours: by scene number when known, otherwise by prompt."""
    seed = scene_number - 1 if scene_number is not None else zlib.crc32(prompt.encode())
    return _PALETTE[seed % len(_PALETTE)]


def build_placeholder_arguments(
    *,
    width_px: int,
    height_px: int,
    colors: tuple[str, str],
    use_gradient: bool,
    title: str | None,
    excerpt: str | None,
) -> list[str]:
    """ffmpeg arguments that write one PNG frame to stdout. Text is drawn only when given."""
    start_color, end_color = colors
    if use_gradient:
        source = (
            f"gradients=s={width_px}x{height_px}:c0={start_color}:c1={end_color}"
            f":x0=0:y0=0:x1={width_px}:y1={height_px}:nb_colors=2"
        )
    else:
        source = f"color=c={start_color}:s={width_px}x{height_px}"

    filters: list[str] = []
    if title:
        filters.append(
            f"drawtext=text='{title}':fontcolor=white:fontsize={height_px // 9}"
            f":x=(w-text_w)/2:y=h/2-text_h-{height_px // 30}"
        )
    if excerpt:
        filters.append(
            f"drawtext=text='{excerpt}':fontcolor=white@0.85:fontsize={height_px // 28}"
            f":line_spacing={height_px // 90}:x=(w-text_w)/2:y=h/2+{height_px // 30}"
        )
    filters.append("format=rgb24")

    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        source,
        "-vf",
        ",".join(filters),
        "-frames:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2pipe",
        "-",
    ]


class PlaceholderImageProvider:
    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        width_px, height_px = PLACEHOLDER_SIZES_PX[aspect_ratio]
        use_gradient, can_draw_text = await asyncio.gather(
            asyncio.to_thread(has_ffmpeg_filter, "gradients"),
            asyncio.to_thread(has_ffmpeg_filter, "drawtext"),
        )
        colors = placeholder_colors(scene_number, prompt)

        def arguments(title: str | None, excerpt: str | None) -> list[str]:
            return build_placeholder_arguments(
                width_px=width_px,
                height_px=height_px,
                colors=colors,
                use_gradient=use_gradient,
                title=title,
                excerpt=excerpt,
            )

        if can_draw_text:
            title = f"Scene {scene_number}" if scene_number is not None else "Placeholder"
            try:
                data = await self._render(arguments(title, prompt_excerpt(prompt)))
                return GeneratedImage(data=data, mime_type=PLACEHOLDER_MIME_TYPE)
            except FfmpegError as error:
                logger.warning("Placeholder text failed, using background only: %s", error)
        else:
            logger.debug("ffmpeg has no drawtext filter; placeholder without text")

        try:
            data = await self._render(arguments(None, None))
        except FfmpegError as error:
            raise ProviderPermanentError(
                f"Placeholder image failed: {error.message}",
                {"provider": "placeholder", **error.details},
            ) from error
        return GeneratedImage(data=data, mime_type=PLACEHOLDER_MIME_TYPE)

    async def _render(self, arguments: list[str]) -> bytes:
        return await run_ffmpeg(arguments, timeout_seconds=PLACEHOLDER_TIMEOUT_SECONDS)
