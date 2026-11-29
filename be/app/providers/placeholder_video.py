"""Free, offline VideoProvider for development and tests: a slow zoom on the first frame,
drawn with local ffmpeg. `start` renders the segment at once (kept in memory until it is
downloaded); `poll` is then done. After a restart the operation is gone and fails, so a
resumed job never hangs. It plans like Wan 2.2 (M27): exact length in whole frames at 16 fps,
at most 8 s per segment, so development shows the plans production makes; it is free."""

import logging
import uuid

from app.db.enums import VideoProviderName, VideoResolution
from app.errors import FfmpegError, ProviderPermanentError
from app.media.ffmpeg import (
    PLACEHOLDER_VIDEO_FPS,
    VIDEO_SIZES_PX,
    build_placeholder_video_arguments,
    run_ffmpeg,
)
from app.providers.base import (
    ComputeUsage,
    GeneratedVideo,
    VideoCapabilities,
    VideoPollResult,
    VideoRequest,
)

logger = logging.getLogger(__name__)

PLACEHOLDER_MODEL = "placeholder-zoom"
RENDER_TIMEOUT_SECONDS = 120.0
# Wan 2.2's longest segment (M25).
PLACEHOLDER_MAX_SECONDS = 8


class PlaceholderVideoProvider:
    def __init__(self) -> None:
        self._finished: dict[str, bytes] = {}

    @property
    def name(self) -> VideoProviderName:
        return VideoProviderName.placeholder

    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities:
        return VideoCapabilities(
            model=PLACEHOLDER_MODEL,
            segment_seconds=(PLACEHOLDER_MAX_SECONDS,),
            fps=PLACEHOLDER_VIDEO_FPS,
            exact_length=True,
            max_seconds=PLACEHOLDER_MAX_SECONDS,
        )

    async def start(self, request: VideoRequest) -> str:
        width_px, height_px = VIDEO_SIZES_PX[request.resolution.value][request.aspect_ratio]
        try:
            video = await run_ffmpeg(
                build_placeholder_video_arguments(
                    width_px=width_px,
                    height_px=height_px,
                    duration_ms=request.exact_duration_ms or request.duration_seconds * 1000,
                ),
                timeout_seconds=RENDER_TIMEOUT_SECONDS,
                input_bytes=request.first_frame.data,
            )
        except FfmpegError as error:
            raise ProviderPermanentError(
                f"The placeholder clip could not be drawn: {error.message}",
                {"provider": "placeholder"},
            ) from error
        name = f"placeholder/operations/{uuid.uuid4()}"
        self._finished[name] = video
        logger.info("Placeholder clip drawn: %s (%d s)", name, request.duration_seconds)
        return name

    async def poll(self, operation_name: str) -> VideoPollResult:
        if operation_name in self._finished:
            return VideoPollResult("done")
        return VideoPollResult("failed", "The placeholder operation was lost (restart).")

    async def download(self, operation_name: str) -> GeneratedVideo:
        video = self._finished.pop(operation_name, None)
        if video is None:
            raise ProviderPermanentError(
                "The placeholder operation was lost (restart).", {"provider": "placeholder"}
            )
        return GeneratedVideo(data=video, mime_type="video/mp4")

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        self._finished.pop(operation_name, None)
        return None
