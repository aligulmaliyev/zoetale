import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.enums import TtsProviderName
from app.errors import InvalidInputError, InvalidTransitionError, ProviderPermanentError
from app.providers.base import Voice
from app.providers.factory import MISSING_KEY_REASON, UnavailableTtsProvider
from app.providers.gemini_tts import GeminiTtsProvider
from app.providers.placeholder_tts import PlaceholderTtsProvider
from app.services.generation_access import GenerationAccess
from app.services.voice_service import TtsProviders, VoiceCatalog
from tests.fakes.providers import GEMINI_UNAVAILABLE_REASON, FakeTtsProvider, fake_tts_providers


async def test_voices_are_cached_per_language() -> None:
    provider = FakeTtsProvider()
    catalog = VoiceCatalog(provider)
    calls: list[str | None] = []
    original = provider.list_voices

    async def counting_list_voices(*, language: str | None = None) -> list[Voice]:
        calls.append(language)
        return await original(language=language)

    provider.list_voices = counting_list_voices  # type: ignore[method-assign]

    first = await catalog.list_voices("az-AZ")
    second = await catalog.list_voices("AZ-az")
    await catalog.list_voices(None)

    assert first == second
    assert calls == ["az-AZ", None]


async def test_expired_cache_fetches_again() -> None:
    provider = FakeTtsProvider()
    catalog = VoiceCatalog(provider, cache_seconds=0)
    provider.voices.pop()

    assert len(await catalog.list_voices(None)) == 1
    provider.voices.clear()
    assert await catalog.list_voices(None) == []


def test_from_settings_with_the_placeholder_engine_is_available_without_a_key() -> None:
    # ElevenLabs set off here, whatever the local .env says.
    settings = Settings(tts_provider="placeholder", elevenlabs_engine="off")
    providers = TtsProviders.from_settings(settings, SecretStr(""))

    assert providers.default is TtsProviderName.gemini
    assert isinstance(providers.provider(TtsProviderName.gemini), PlaceholderTtsProvider)
    assert [(status.name, status.is_available) for status in providers.statuses()] == [
        (TtsProviderName.gemini, True),
        # M28: ElevenLabs is off unless ELEVENLABS_ENGINE sets it up.
        (TtsProviderName.elevenlabs, False),
    ]


def test_from_settings_with_the_gemini_engine_needs_the_key() -> None:
    providers = TtsProviders.from_settings(
        Settings(gemini_tts_model="tts-model", tts_provider="gemini"), SecretStr("")
    )

    assert isinstance(providers.provider(TtsProviderName.gemini), UnavailableTtsProvider)
    assert providers.unavailable_reason(TtsProviderName.gemini) == MISSING_KEY_REASON
    providers.check_voice(TtsProviderName.gemini, "Kore")


def test_from_settings_with_a_key_is_available() -> None:
    providers = TtsProviders.from_settings(
        Settings(gemini_tts_model="tts-model", tts_provider="gemini"), SecretStr("key")
    )

    assert isinstance(providers.provider(TtsProviderName.gemini), GeminiTtsProvider)
    assert providers.unavailable_reason(TtsProviderName.gemini) is None


async def test_for_requests_follows_the_platform_key() -> None:
    settings = Settings(gemini_tts_model="tts-model", tts_provider="gemini")
    without = TtsProviders.for_requests(
        settings, GenerationAccess.from_settings(settings, has_key=False)
    )
    with_key = TtsProviders.for_requests(
        settings, GenerationAccess.from_settings(settings, has_key=True)
    )

    with pytest.raises(InvalidTransitionError, match="GEMINI_API_KEY"):
        without.check_available(TtsProviderName.gemini)
    without.check_voice(TtsProviderName.gemini, "Kore")
    assert await without.list_voices(TtsProviderName.gemini, "az-AZ")
    with_key.check_available(TtsProviderName.gemini)


def test_check_available_is_409_with_the_reason() -> None:
    fake_tts_providers().check_available(TtsProviderName.gemini)
    with pytest.raises(InvalidTransitionError, match="GEMINI_API_KEY is not set"):
        fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON).check_available(
            TtsProviderName.gemini
        )


def test_check_voice_validates_the_voice() -> None:
    providers = fake_tts_providers(FakeTtsProvider())

    providers.check_voice(TtsProviderName.gemini, "Kore")
    providers.check_voice(TtsProviderName.gemini, "voice_designed1")
    with pytest.raises(InvalidInputError, match="not a voice of the gemini"):
        providers.check_voice(TtsProviderName.gemini, "en-US-AriaNeural")


def test_check_voice_for_an_unavailable_provider_is_422() -> None:
    providers = fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON)
    with pytest.raises(InvalidInputError, match="not available"):
        providers.check_voice(TtsProviderName.gemini, "Kore")


async def test_voices_are_multilingual() -> None:
    providers = fake_tts_providers(FakeTtsProvider())

    azerbaijani = await providers.list_voices(TtsProviderName.gemini, "az-AZ")
    every = await providers.list_voices(TtsProviderName.gemini, None)

    assert [voice.short_name for voice in azerbaijani] == ["Kore", "Puck"]
    assert azerbaijani == every
    with pytest.raises(InvalidTransitionError):
        await fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON).list_voices(
            TtsProviderName.gemini, None
        )


async def test_unavailable_provider_fails_every_call_permanently() -> None:
    provider = UnavailableTtsProvider(
        TtsProviderName.gemini, "GEMINI_API_KEY is not set.", can_list_voices=False
    )

    with pytest.raises(ProviderPermanentError, match="GEMINI_API_KEY is not set"):
        await provider.synthesize(text="Hi.", voice="Kore")
    assert provider.is_valid_voice("Kore") is False
