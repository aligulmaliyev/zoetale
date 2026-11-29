import asyncio
import hashlib
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import SecretStr

from app.config import Settings
from app.db.enums import FeatureKey, TtsProviderName
from app.errors import InvalidInputError, InvalidTransitionError
from app.providers.base import TtsProvider, Voice, VoiceGender
from app.providers.factory import (
    UnavailableTtsProvider,
    create_tts_provider,
    is_platform_tts,
    tts_configuration_problem,
)
from app.services.generation_access import (
    GenerationAccess,
    check_can_use_platform_engines,
    check_feature,
)

VOICE_CACHE_SECONDS = 3600.0


class VoiceCatalog:
    """TTS voices per language, cached: the list rarely changes and each fetch is a network call."""

    def __init__(
        self, tts_provider: TtsProvider, *, cache_seconds: float = VOICE_CACHE_SECONDS
    ) -> None:
        self._tts_provider = tts_provider
        self._cache_seconds = cache_seconds
        self._cache: dict[str | None, tuple[float, list[Voice]]] = {}
        self._lock = asyncio.Lock()

    async def list_voices(self, language: str | None) -> list[Voice]:
        key = language.lower() if language else None
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None and time.monotonic() - cached[0] < self._cache_seconds:
                return cached[1]
            voices = await self._tts_provider.list_voices(language=language)
            self._cache[key] = (time.monotonic(), voices)
            return voices


@dataclass(frozen=True)
class TtsProviderStatus:
    name: TtsProviderName
    is_available: bool
    unavailable_reason: str | None
    # M28: paid by the platform (ElevenLabs), not the user's key.
    is_platform: bool = False


# M28: voice lists that come from the network (ElevenLabs) are kept for the whole process,
# one per engine and key; request-scoped providers are rebuilt on every request.
_shared_catalogs: dict[str, VoiceCatalog] = {}


def _shared_catalog_key(name: TtsProviderName, settings: Settings) -> str | None:
    if name is not TtsProviderName.elevenlabs or settings.elevenlabs_engine != "elevenlabs":
        return None
    key = settings.elevenlabs_api_key.get_secret_value()
    return f"{name}:{hashlib.sha256(key.encode()).hexdigest()}"


class TtsProviders:
    """Every TTS provider, usable side by side: each series or narration project names its
    own (`gemini`, M28 `elevenlabs`)."""

    def __init__(
        self,
        providers: Mapping[TtsProviderName, TtsProvider],
        *,
        default: TtsProviderName,
        unavailable_reasons: Mapping[TtsProviderName, str] | None = None,
        cache_seconds: float = VOICE_CACHE_SECONDS,
        shared_catalogs: Mapping[TtsProviderName, str] | None = None,
    ) -> None:
        self._providers = dict(providers)
        self._unavailable_reasons = dict(unavailable_reasons or {})
        self._catalogs: dict[TtsProviderName, VoiceCatalog] = {}
        for name, provider in self._providers.items():
            if not _can_list_voices(provider):
                continue
            shared_key = (shared_catalogs or {}).get(name)
            if shared_key is None:
                self._catalogs[name] = VoiceCatalog(provider, cache_seconds=cache_seconds)
            else:
                self._catalogs[name] = _shared_catalogs.setdefault(
                    shared_key, VoiceCatalog(provider, cache_seconds=cache_seconds)
                )
        self.default = default

    @classmethod
    def from_settings(cls, settings: Settings, api_key: SecretStr) -> "TtsProviders":
        """The providers of one job, Gemini paid with `api_key` (empty: Gemini cannot
        speak); ElevenLabs is the platform's (M28)."""
        providers = {name: create_tts_provider(name, settings, api_key) for name in TtsProviderName}
        reasons = {
            name: provider.reason
            for name, provider in providers.items()
            if isinstance(provider, UnavailableTtsProvider)
        }
        return cls(
            providers,
            default=TtsProviderName.gemini,
            unavailable_reasons=reasons,
            shared_catalogs=_shared_keys(settings),
        )

    @classmethod
    def for_requests(cls, settings: Settings, access: GenerationAccess) -> "TtsProviders":
        """What a request needs: voice lists and checks, and whether the user could generate
        audio now (their key for Gemini; M28: their role for ElevenLabs, a platform engine;
        a configuration problem)."""
        providers = {
            name: create_tts_provider(name, settings, SecretStr("")) for name in TtsProviderName
        }
        reasons: dict[TtsProviderName, str] = {}
        for name in TtsProviderName:
            reason = tts_configuration_problem(name, settings) or (
                access.platform_engine_reason()
                if is_platform_tts(name)
                else access.unavailable_reason("tts")
            )
            if reason is not None:
                reasons[name] = reason
        return cls(
            providers,
            default=TtsProviderName.gemini,
            unavailable_reasons=reasons,
            shared_catalogs=_shared_keys(settings),
        )

    def statuses(self) -> list[TtsProviderStatus]:
        return [
            TtsProviderStatus(
                name=name,
                is_available=self.unavailable_reason(name) is None,
                unavailable_reason=self.unavailable_reason(name),
                is_platform=is_platform_tts(name),
            )
            for name in TtsProviderName
        ]

    def unavailable_reason(self, name: TtsProviderName) -> str | None:
        if name not in self._providers:
            return "Not configured."
        return self._unavailable_reasons.get(name)

    def provider(self, name: TtsProviderName) -> TtsProvider:
        """The provider for a project; an unavailable one fails every call permanently."""
        return self._providers[name]

    def check_available(self, name: TtsProviderName) -> None:
        """409 when audio cannot be generated with this provider (e.g. no API key); M28:
        403 `engine_not_allowed` for a platform provider the user's role may not use."""
        if is_platform_tts(name):
            check_can_use_platform_engines()
            check_feature(FeatureKey.elevenlabs)
        reason = self.unavailable_reason(name)
        if reason is not None:
            raise InvalidTransitionError(
                f"The TTS provider '{name}' is not available: {reason} "
                "Configure it, or switch the project to another provider and voice.",
                details={"tts_provider": str(name), "reason": reason},
            )

    def check_voice(self, name: TtsProviderName, voice: str) -> None:
        """422 unless `voice` is one of the provider's voice IDs. Works without the user's
        key (voices are static data), so projects and characters can be set up first."""
        reason = self.unavailable_reason(name)
        if name not in self._catalogs and reason is not None:
            raise InvalidInputError(
                f"The TTS provider '{name}' is not available: {reason}",
                details={"tts_provider": str(name), "reason": reason},
            )
        if not self._providers[name].is_valid_voice(voice):
            raise InvalidInputError(
                f"'{voice}' is not a voice of the {name} TTS provider; "
                "pick one from its voice list.",
                details={"tts_provider": str(name), "voice_name": voice},
            )

    async def list_voices(self, name: TtsProviderName, language: str | None) -> list[Voice]:
        """The provider's voices; 409 only when it cannot even list them (configuration)."""
        if name not in self._catalogs:
            self.check_available(name)
        return await self._catalogs[name].list_voices(language)


def _shared_keys(settings: Settings) -> dict[TtsProviderName, str]:
    return {
        name: key
        for name in TtsProviderName
        if (key := _shared_catalog_key(name, settings)) is not None
    }


def _can_list_voices(provider: TtsProvider) -> bool:
    return not isinstance(provider, UnavailableTtsProvider) or provider.can_list_voices


def pick_character_voices(
    genders: Sequence[VoiceGender], voices: Sequence[Voice], *, narrator_voice: str
) -> list[str]:
    """Default voices for new characters, one per gender hint (pure, deterministic).

    Prefers a voice of the matching gender (voices without a gender match any), then a
    voice nobody uses yet, the narrator included; repeats voices only when there are too
    few. Without any voice the narrator's voice is used.
    """
    ordered = sorted(voices, key=lambda voice: voice.short_name)
    used = {narrator_voice}
    picked: list[str] = []
    for gender in genders:
        matching = [voice for voice in ordered if _matches_gender(voice, gender)] or ordered
        unused = [voice for voice in matching if voice.short_name not in used]
        pool = unused or matching
        choice = pool[0].short_name if pool else narrator_voice
        used.add(choice)
        picked.append(choice)
    return picked


def _matches_gender(voice: Voice, gender: VoiceGender) -> bool:
    if gender == "neutral" or voice.gender is None:
        return True
    return voice.gender.casefold() == gender
