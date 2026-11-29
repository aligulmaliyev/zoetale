"""The fakes must stay drop-in replacements for the real providers (checked by mypy too)."""

from app.providers.base import ImageProvider, TextProvider, TtsProvider
from app.providers.factory import UnavailableTtsProvider
from app.providers.gemini_image import GeminiImageProvider
from app.providers.gemini_text import GeminiTextProvider
from app.providers.gemini_tts import GeminiTtsProvider
from app.providers.placeholder_image import PlaceholderImageProvider
from app.providers.placeholder_text import PlaceholderTextProvider
from app.providers.placeholder_tts import PlaceholderTtsProvider
from tests.fakes.providers import FakeImageProvider, FakeTextProvider, FakeTtsProvider

_TEXT_PROVIDERS: tuple[type[TextProvider], ...] = (
    GeminiTextProvider,
    PlaceholderTextProvider,
    FakeTextProvider,
)
_IMAGE_PROVIDERS: tuple[type[ImageProvider], ...] = (
    GeminiImageProvider,
    PlaceholderImageProvider,
    FakeImageProvider,
)
_TTS_PROVIDERS: tuple[type[TtsProvider], ...] = (
    GeminiTtsProvider,
    PlaceholderTtsProvider,
    UnavailableTtsProvider,
    FakeTtsProvider,
)


async def test_fake_text_provider_returns_requested_scene_count() -> None:
    provider: TextProvider = FakeTextProvider()

    script = await provider.generate_script(
        topic="tea", language="en-US", scene_count=4, target_duration_seconds=30
    )

    assert len(script.scenes) == 4


async def test_fake_image_provider_returns_png() -> None:
    provider: ImageProvider = FakeImageProvider()

    image = await provider.generate_image(prompt="a fox", aspect_ratio="16:9")

    assert image.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert image.mime_type == "image/png"


async def test_fake_tts_provider_records_calls_and_speaks_gemini_voices() -> None:
    fake = FakeTtsProvider()
    provider: TtsProvider = fake

    audio = await provider.synthesize(text="Hello.", voice="Kore", style="calm")
    voices = await provider.list_voices(language="az-AZ")

    assert audio.audio_mp3
    assert "Hello." in audio.subtitles_srt
    assert fake.calls[0]["voice"] == "Kore"
    assert fake.calls[0]["style"] == "calm"
    assert provider.is_valid_voice("Kore")
    assert provider.is_valid_voice("voice_designed1")
    assert not provider.is_valid_voice("en-US-AriaNeural")
    assert [voice.short_name for voice in voices] == ["Kore", "Puck"]
