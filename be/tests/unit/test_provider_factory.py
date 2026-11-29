"""Providers are built with an explicit key (M22): a Gemini engine without one is an
`Unavailable...` stand-in that keeps its metadata and refuses paid calls."""

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import TtsProviderName, VideoProviderName, VideoResolution
from app.errors import ProviderPermanentError
from app.providers.factory import (
    MISSING_KEY_REASON,
    UnavailableImageProvider,
    UnavailableMusicProvider,
    UnavailableTextProvider,
    UnavailableTtsProvider,
    UnavailableVideoProvider,
    create_image_provider,
    create_music_provider,
    create_text_provider,
    create_tts_provider,
    create_video_provider,
    create_voice_designer,
    is_real_engine,
    server_key,
)
from app.providers.gemini_image import GeminiImageProvider
from app.providers.gemini_text import GeminiTextProvider
from app.providers.gemini_tts import GeminiTtsProvider
from app.providers.gemini_voice_design import UnavailableVoiceDesigner
from app.providers.placeholder_image import PlaceholderImageProvider
from app.providers.placeholder_text import PlaceholderTextProvider
from app.providers.placeholder_tts import PlaceholderTtsProvider

KEY = SecretStr("test-key")
NO_KEY = SecretStr("")


def test_placeholders_are_the_defaults() -> None:
    for field in ("image_provider", "text_provider", "tts_provider", "video_provider"):
        assert Settings.model_fields[field].default == "placeholder"


def test_placeholders_need_no_key() -> None:
    settings = Settings(image_provider="placeholder", text_provider="placeholder")

    assert isinstance(create_image_provider(settings, NO_KEY), PlaceholderImageProvider)
    assert isinstance(create_text_provider(settings, NO_KEY), PlaceholderTextProvider)
    tts = create_tts_provider(TtsProviderName.gemini, Settings(tts_provider="placeholder"), NO_KEY)
    assert isinstance(tts, PlaceholderTtsProvider)


def test_gemini_engines_are_built_with_the_given_key() -> None:
    settings = Settings(
        image_provider="gemini",
        text_provider="gemini",
        tts_provider="gemini",
        gemini_image_model="image-model",
        gemini_text_model="text-model",
        gemini_tts_model="tts-model",
    )

    assert isinstance(create_image_provider(settings, KEY), GeminiImageProvider)
    assert isinstance(create_text_provider(settings, KEY), GeminiTextProvider)
    assert isinstance(create_tts_provider(TtsProviderName.gemini, settings, KEY), GeminiTtsProvider)


async def test_gemini_engines_without_a_key_refuse_paid_calls() -> None:
    settings = Settings(
        image_provider="gemini",
        text_provider="gemini",
        music_provider="gemini",
        gemini_api_key=SecretStr("the-server-key-is-not-used-implicitly"),
    )

    text = create_text_provider(settings, NO_KEY)
    image = create_image_provider(settings, NO_KEY)
    music = create_music_provider(settings, NO_KEY)
    designer = create_voice_designer(settings, NO_KEY)
    assert isinstance(text, UnavailableTextProvider)
    assert isinstance(image, UnavailableImageProvider)
    assert isinstance(music, UnavailableMusicProvider) and music.model
    assert isinstance(designer, UnavailableVoiceDesigner)
    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY"):
        await text.write_motion_prompt(scene=None)  # type: ignore[arg-type]
    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY"):
        await image.generate_image(prompt="x", aspect_ratio="16:9")
    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY"):
        await designer.create_voice(prompt="x")


def test_veo_is_refused_and_wan_without_an_endpoint_still_plans_like_wan() -> None:
    """M27: a stale VIDEO_PROVIDER=gemini stops the server instead of changing its clips."""
    with pytest.raises(ValueError, match="Veo was removed"):
        Settings(video_provider="gemini")  # type: ignore[arg-type]
    wan = create_video_provider(Settings(video_provider="runpod_wan"), storage=None)

    assert isinstance(wan, UnavailableVideoProvider)
    assert wan.name is VideoProviderName.runpod_wan
    capabilities = wan.capabilities(VideoResolution.p1080)
    assert (capabilities.exact_length, capabilities.fps, capabilities.max_seconds) == (True, 16, 8)


async def test_gemini_tts_without_a_key_lists_and_checks_voices_but_cannot_speak() -> None:
    settings = Settings(tts_provider="gemini", gemini_tts_model="tts-model")

    provider = create_tts_provider(TtsProviderName.gemini, settings, NO_KEY)

    assert isinstance(provider, UnavailableTtsProvider) and provider.reason == MISSING_KEY_REASON
    assert provider.is_valid_voice("Kore") and not provider.is_valid_voice("en-US-AriaNeural")
    assert any(voice.short_name == "Kore" for voice in await provider.list_voices())
    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY"):
        await provider.synthesize(text="Hi.", voice="Kore")


def test_a_missing_tts_model_is_a_configuration_problem() -> None:
    settings = Settings(tts_provider="gemini", gemini_tts_model="")

    provider = create_tts_provider(TtsProviderName.gemini, settings, KEY)

    assert isinstance(provider, UnavailableTtsProvider)
    assert provider.reason == "GEMINI_TTS_MODEL is not set." and not provider.can_list_voices


def test_the_platform_key_pays_in_every_environment() -> None:
    # M42: the platform pays for everyone's work, in production too.
    for app_env in ("development", "production"):
        settings = Settings(app_env=app_env, gemini_api_key=SecretStr("platform-key"))
        assert server_key(settings).get_secret_value() == "platform-key"


def test_real_engines() -> None:
    settings = Settings(text_provider="gemini", image_provider="placeholder")

    assert is_real_engine(settings, "text") and not is_real_engine(settings, "image")
    assert is_real_engine(settings, "voice_design")
