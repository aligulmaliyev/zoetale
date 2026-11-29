"""Free, offline TTS for development and tests: silent audio as long as the text would take
to speak, with sentence subtitles. It speaks Gemini voice IDs, so projects made with it keep
working when TTS_PROVIDER switches to gemini; M28: its ElevenLabs twin speaks ElevenLabs-shaped
voice IDs (a fixed list of test voices) and also gives estimated word timings, so the word
path works offline."""

import logging

from app.config import Settings
from app.media.captions import cue_words
from app.media.ffmpeg import build_silent_mp3_arguments, run_ffmpeg_to_file
from app.media.subtitles import build_proportional_srt, parse_srt
from app.providers.base import SynthesizedAudio, Voice
from app.providers.elevenlabs_tts import is_elevenlabs_voice_id
from app.providers.gemini_voices import is_gemini_voice_id, prebuilt_voices

logger = logging.getLogger(__name__)

SILENCE_TIMEOUT_SECONDS = 30.0


def placeholder_duration_ms(text: str, *, chars_per_second: float, min_ms: int) -> int:
    """How long the text takes to speak: non-space characters at `chars_per_second`,
    never shorter than `min_ms` (pure, deterministic)."""
    characters = sum(1 for character in text if not character.isspace())
    return max(min_ms, round(characters / chars_per_second * 1000))


class PlaceholderTtsProvider:
    """Ignores voice and style; accepts the same voice IDs as Gemini TTS."""

    def __init__(self, *, chars_per_second: float, min_ms: int) -> None:
        self._chars_per_second = chars_per_second
        self._min_ms = min_ms

    @classmethod
    def from_settings(cls, settings: Settings) -> "PlaceholderTtsProvider":
        return cls(
            chars_per_second=settings.placeholder_tts_chars_per_second,
            min_ms=settings.placeholder_tts_min_ms,
        )

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        duration_ms = placeholder_duration_ms(
            text, chars_per_second=self._chars_per_second, min_ms=self._min_ms
        )
        audio = await run_ffmpeg_to_file(
            lambda path: build_silent_mp3_arguments(duration_ms, path),
            file_name="silence.mp3",
            timeout_seconds=SILENCE_TIMEOUT_SECONDS,
        )
        logger.info(
            "Placeholder TTS: voice=%s text_chars=%d duration_ms=%d", voice, len(text), duration_ms
        )
        return SynthesizedAudio(
            audio_mp3=audio,
            subtitles_srt=build_proportional_srt(text, duration_ms),
            duration_ms=duration_ms,
        )

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        return prebuilt_voices(language)

    def is_valid_voice(self, voice: str) -> bool:
        return is_gemini_voice_id(voice)


# Test voices with ElevenLabs-shaped IDs (20 letters and digits): (ID, name, gender, labels).
PLACEHOLDER_ELEVENLABS_VOICES: tuple[tuple[str, str, str, str], ...] = (
    ("TestVoiceAyla0000001", "Test voice Ayla", "female", "young, warm, narration"),
    ("TestVoiceBora0000002", "Test voice Bora", "male", "middle aged, deep, narration"),
    ("TestVoiceCeren000003", "Test voice Ceren", "female", "young, bright, characters"),
    ("TestVoiceDemir000004", "Test voice Demir", "male", "old, raspy, characters"),
    ("TestVoiceElif0000005", "Test voice Elif", "female", "child, playful, characters"),
    ("TestVoiceFuad0000006", "Test voice Fuad", "male", "young, energetic, characters"),
    ("TestVoiceGunel000007", "Test voice Gunel", "female", "middle aged, calm, narration"),
    ("TestVoiceHasan000008", "Test voice Hasan", "male", "child, curious, characters"),
)


class PlaceholderElevenLabsTtsProvider(PlaceholderTtsProvider):
    """The free stand-in for ElevenLabs (`ELEVENLABS_ENGINE=placeholder`): silent audio, test
    voices, and word timings estimated like the captions' (never charged)."""

    @classmethod
    def from_settings(cls, settings: Settings) -> "PlaceholderElevenLabsTtsProvider":
        return cls(
            chars_per_second=settings.placeholder_tts_chars_per_second,
            min_ms=settings.placeholder_tts_min_ms,
        )

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        audio = await super().synthesize(text=text, voice=voice, style=style)
        words = tuple(word for cue in parse_srt(audio.subtitles_srt) for word in cue_words(cue))
        return SynthesizedAudio(
            audio_mp3=audio.audio_mp3,
            subtitles_srt=audio.subtitles_srt,
            words=words or None,
            duration_ms=audio.duration_ms,
        )

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        return [
            Voice(
                short_name=voice_id,
                locale="",
                gender=gender,
                friendly_name=name,
                description=labels,
            )
            for voice_id, name, gender, labels in PLACEHOLDER_ELEVENLABS_VOICES
        ]

    def is_valid_voice(self, voice: str) -> bool:
        return is_elevenlabs_voice_id(voice)
