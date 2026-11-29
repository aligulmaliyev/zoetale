"""Free, offline MusicProvider for development and tests: a soft chord drawn with ffmpeg,
chosen from the prompt (the same prompt gives the same chord), as long as a Lyria clip."""

import zlib

from app.errors import FfmpegError, ProviderPermanentError
from app.media.ffmpeg import build_placeholder_music_arguments, run_ffmpeg
from app.providers.base import GeneratedMusic

PLACEHOLDER_MUSIC_MODEL = "placeholder-music"
PLACEHOLDER_MUSIC_SECONDS = 30
RENDER_TIMEOUT_SECONDS = 60.0
# Major triads (root, third, fifth) in Hz; one is picked from the prompt.
_CHORDS: tuple[tuple[float, ...], ...] = (
    (261.63, 329.63, 392.0),
    (293.66, 369.99, 440.0),
    (220.0, 277.18, 329.63),
    (196.0, 246.94, 293.66),
)


def chord_for(prompt: str) -> tuple[float, ...]:
    return _CHORDS[zlib.crc32(prompt.encode()) % len(_CHORDS)]


class PlaceholderMusicProvider:
    def __init__(self, *, duration_seconds: int = PLACEHOLDER_MUSIC_SECONDS) -> None:
        self._duration_seconds = duration_seconds

    @property
    def model(self) -> str:
        return PLACEHOLDER_MUSIC_MODEL

    async def generate(self, *, prompt: str) -> GeneratedMusic:
        try:
            data = await run_ffmpeg(
                build_placeholder_music_arguments(
                    frequencies_hz=chord_for(prompt), duration_seconds=self._duration_seconds
                ),
                timeout_seconds=RENDER_TIMEOUT_SECONDS,
            )
        except FfmpegError as error:
            raise ProviderPermanentError(
                f"The placeholder music could not be drawn: {error.message}",
                {"provider": "placeholder"},
            ) from error
        return GeneratedMusic(data=data, mime_type="audio/mpeg", model=PLACEHOLDER_MUSIC_MODEL)
