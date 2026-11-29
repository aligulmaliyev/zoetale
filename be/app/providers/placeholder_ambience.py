"""Free, offline AmbienceProvider for development and tests (M31): a quiet, deterministic
brown noise drawn with local ffmpeg, the same as the placeholder clips' sound. `start` draws
it at once (kept in memory until it is downloaded); after a restart the operation is gone
and fails, so a resumed job never hangs."""

import uuid

from app.db.enums import AmbienceProviderName
from app.errors import FfmpegError, ProviderPermanentError
from app.media.ffmpeg import build_placeholder_ambience_arguments, run_ffmpeg
from app.providers.base import (
    AmbienceRequest,
    ComputeUsage,
    GeneratedAmbience,
    VideoPollResult,
)

PLACEHOLDER_AMBIENCE_MODEL = "placeholder-brown-noise"
_FFMPEG_TIMEOUT_SECONDS = 60.0


class PlaceholderAmbienceProvider:
    def __init__(self) -> None:
        self._finished: dict[str, bytes] = {}

    @property
    def name(self) -> AmbienceProviderName:
        return AmbienceProviderName.placeholder

    @property
    def model(self) -> str:
        return PLACEHOLDER_AMBIENCE_MODEL

    async def start(self, request: AmbienceRequest) -> str:
        try:
            sound = await run_ffmpeg(
                build_placeholder_ambience_arguments(duration_ms=request.duration_ms),
                timeout_seconds=_FFMPEG_TIMEOUT_SECONDS,
            )
        except FfmpegError as error:
            raise ProviderPermanentError(
                f"The placeholder sound could not be drawn: {error.message}",
                {"provider": "placeholder", "nothing_started": True},
            ) from error
        name = f"placeholder/ambience/{uuid.uuid4()}"
        self._finished[name] = sound
        return name

    async def poll(self, operation_name: str) -> VideoPollResult:
        if operation_name in self._finished:
            return VideoPollResult("done")
        return VideoPollResult("failed", "The placeholder operation was lost (restart).")

    async def download(self, operation_name: str) -> GeneratedAmbience:
        sound = self._finished.pop(operation_name, None)
        if sound is None:
            raise ProviderPermanentError(
                "The placeholder operation was lost (restart).", {"provider": "placeholder"}
            )
        return GeneratedAmbience(data=sound, mime_type="audio/flac")

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        self._finished.pop(operation_name, None)
        return None
