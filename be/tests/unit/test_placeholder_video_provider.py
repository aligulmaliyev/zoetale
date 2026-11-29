"""The free placeholder video provider: plans like Wan 2.2 (exact length, 16 fps, at most
8 s per segment), done at once, and an operation lost on restart fails instead of hanging."""

import shutil

import pytest

from app.db.enums import VideoResolution
from app.errors import ProviderPermanentError
from app.providers.base import GeneratedImage, VideoRequest
from app.providers.placeholder_video import PlaceholderVideoProvider
from tests.fakes.providers import tiny_png

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")


def test_it_plans_like_wan() -> None:
    for resolution in VideoResolution:
        capabilities = PlaceholderVideoProvider().capabilities(resolution)
        assert (capabilities.exact_length, capabilities.fps, capabilities.longest_seconds) == (
            True,
            16,
            8,
        )


@requires_ffmpeg
async def test_a_segment_is_drawn_once_and_downloaded_once() -> None:
    provider = PlaceholderVideoProvider()
    request = VideoRequest(
        first_frame=GeneratedImage(tiny_png(64, 36), "image/png"),
        prompt="A slow zoom.",
        negative_prompt="",
        duration_seconds=4,
        aspect_ratio="16:9",
        resolution=VideoResolution.p720,
        exact_duration_ms=3500,
    )

    name = await provider.start(request)
    assert (await provider.poll(name)).state == "done"
    video = await provider.download(name)

    assert video.mime_type == "video/mp4"
    assert video.data[4:8] == b"ftyp"
    with pytest.raises(ProviderPermanentError):
        await provider.download(name)


async def test_an_operation_lost_on_restart_fails() -> None:
    result = await PlaceholderVideoProvider().poll("placeholder/operations/gone")

    assert result.state == "failed"
