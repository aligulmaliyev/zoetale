import shutil
import struct

import pytest

from app.errors import FfmpegError
from app.media.ffmpeg import run_ffmpeg
from app.providers import placeholder_image
from app.providers.base import AspectRatio
from app.providers.placeholder_image import (
    PROMPT_EXCERPT_CHARS,
    PlaceholderImageProvider,
    build_placeholder_arguments,
    placeholder_colors,
    prompt_excerpt,
    sanitize_text,
)

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")


def _png_size(data: bytes) -> tuple[int, int]:
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width_px, height_px = struct.unpack(">II", data[16:24])
    return width_px, height_px


@requires_ffmpeg
@pytest.mark.parametrize(
    ("aspect_ratio", "expected_size"),
    [("16:9", (1920, 1080)), ("9:16", (1080, 1920))],
)
async def test_generates_png_in_requested_aspect_ratio(
    aspect_ratio: AspectRatio, expected_size: tuple[int, int]
) -> None:
    image = await PlaceholderImageProvider().generate_image(
        prompt="A red fox in deep snow", aspect_ratio=aspect_ratio, scene_number=2
    )

    assert image.mime_type == "image/png"
    assert _png_size(image.data) == expected_size


@requires_ffmpeg
async def test_without_drawtext_returns_background_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(placeholder_image, "has_ffmpeg_filter", lambda name: name != "drawtext")
    rendered: list[list[str]] = []

    async def recording_run(arguments: list[str], *, timeout_seconds: float) -> bytes:
        rendered.append(arguments)
        return await run_ffmpeg(arguments, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(placeholder_image, "run_ffmpeg", recording_run)

    image = await PlaceholderImageProvider().generate_image(prompt="a fox", aspect_ratio="16:9")

    assert _png_size(image.data) == (1920, 1080)
    assert len(rendered) == 1
    assert "drawtext" not in " ".join(rendered[0])


async def test_failed_text_render_falls_back_to_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(placeholder_image, "has_ffmpeg_filter", lambda name: True)
    rendered: list[list[str]] = []

    async def fake_run(arguments: list[str], *, timeout_seconds: float) -> bytes:
        rendered.append(arguments)
        if "drawtext" in " ".join(arguments):
            raise FfmpegError("Cannot find a valid font")
        return b"background"

    monkeypatch.setattr(placeholder_image, "run_ffmpeg", fake_run)

    image = await PlaceholderImageProvider().generate_image(
        prompt="a fox", aspect_ratio="9:16", scene_number=1
    )

    assert image.data == b"background"
    assert len(rendered) == 2


def test_arguments_draw_scene_number_and_excerpt_on_gradient() -> None:
    arguments = build_placeholder_arguments(
        width_px=1920,
        height_px=1080,
        colors=("0x000000", "0xffffff"),
        use_gradient=True,
        title="Scene 3",
        excerpt="A red fox",
    )

    source = arguments[arguments.index("-i") + 1]
    filters = arguments[arguments.index("-vf") + 1]
    assert source.startswith("gradients=s=1920x1080:c0=0x000000:c1=0xffffff")
    assert "drawtext=text='Scene 3'" in filters
    assert "drawtext=text='A red fox'" in filters
    assert arguments[-3:] == ["-f", "image2pipe", "-"]


def test_arguments_without_gradient_or_text_use_solid_color() -> None:
    arguments = build_placeholder_arguments(
        width_px=1080,
        height_px=1920,
        colors=("0x123456", "0xabcdef"),
        use_gradient=False,
        title=None,
        excerpt=None,
    )

    assert "color=c=0x123456:s=1080x1920" in arguments
    assert arguments[arguments.index("-vf") + 1] == "format=rgb24"


def test_text_is_stripped_of_filtergraph_special_characters() -> None:
    assert sanitize_text("It's 50%: a\\b, c=d; %{pts}") == "It s 50 a b c d pts"


def test_prompt_excerpt_is_short_and_wrapped() -> None:
    excerpt = prompt_excerpt("word " * 100)

    assert len(excerpt) <= PROMPT_EXCERPT_CHARS
    assert excerpt.endswith("...")
    assert "\n" in excerpt


def test_colors_are_stable_per_scene() -> None:
    assert placeholder_colors(1, "a") == placeholder_colors(1, "b")
    assert placeholder_colors(1, "a") != placeholder_colors(2, "a")
