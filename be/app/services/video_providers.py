"""Every video provider of the server, side by side (M25), like `TtsProviders`.

M27 (Veo removed): AI clips are made by one engine, `VIDEO_PROVIDER` (free placeholder clips,
or Wan 2.2 on the platform's RunPod endpoint); a lip-sync scene always uses the talking-head
endpoint. A queued clip is finished by the provider it names (`VideoClipAsset.provider`),
whatever the server is configured with afterwards. Providers are built only by the factory;
none is paid with a user's key (the RunPod engines with the platform's, as unavailable
stand-ins when not configured).
"""

from app.config import Settings
from app.db.enums import AmbienceProviderName, VideoProviderName
from app.errors import InvalidTransitionError
from app.providers.base import AmbienceProvider, VideoProvider
from app.providers.elevenlabs_sfx import SFX_MAX_CLIP_MS
from app.providers.factory import (
    UnavailableAmbienceProvider,
    UnavailableVideoProvider,
    create_ambience_provider,
    create_object_storage,
    create_runpod_video_provider,
    create_video_provider,
)
from app.providers.runpod_foley import FOLEY_MAX_DURATION_MS

PLATFORM_PROVIDERS = frozenset(
    {VideoProviderName.runpod_wan, VideoProviderName.runpod_talking_head}
)


def is_platform_provider(name: VideoProviderName) -> bool:
    """A platform engine (M25): paid by the platform, open to allowed roles only."""
    return name in PLATFORM_PROVIDERS


class VideoProviders:
    def __init__(
        self,
        ai: VideoProvider,
        *,
        talking_head: VideoProvider | None = None,
        ambience: AmbienceProvider | None = None,
    ) -> None:
        self._ai = ai
        self._talking_head = talking_head
        self._ambience = ambience

    @classmethod
    def from_settings(cls, settings: Settings) -> "VideoProviders":
        """The AI clip engine and the lip-sync talking head (platform engines)."""
        storage = create_object_storage(settings)
        return cls(
            create_video_provider(settings, storage=storage),
            talking_head=create_runpod_video_provider(
                settings, VideoProviderName.runpod_talking_head, storage=storage
            ),
            ambience=create_ambience_provider(settings, storage=storage),
        )

    @classmethod
    def only(cls, provider: VideoProvider) -> "VideoProviders":
        """One provider for AI clips and no talking head (the CLI, tests with a fake)."""
        return cls(provider)

    def ai(self) -> VideoProvider:
        """The provider AI clips (`clip_source = ai`) are made with."""
        return self._ai

    def talking_head(self) -> VideoProvider:
        """The provider of lip-sync clips; 409 when the server has none."""
        if self._talking_head is None:
            raise InvalidTransitionError(
                "Lip-sync clips are not available on this server.",
                details={"reason": "engine_not_configured"},
            )
        return self._talking_head

    def has_talking_head(self) -> bool:
        """Whether lip-sync clips can be made on this server (M32: scripts plan them)."""
        return self._talking_head is not None and unavailable_reason(self._talking_head) is None

    def ambience(self) -> AmbienceProvider | None:
        """Who makes a clip's sound (M31); None when the server makes none (off)."""
        return self._ambience

    def ambience_by_name(self, name: AmbienceProviderName) -> AmbienceProvider | None:
        """The sound provider a queued job used; None when the server no longer has it."""
        ambience = self._ambience
        return ambience if ambience is not None and ambience.name is name else None

    def by_name(self, name: VideoProviderName) -> VideoProvider | None:
        """The provider a queued clip names; None when the server no longer has it (e.g.
        VIDEO_PROVIDER changed since the clip was queued, or an older Veo clip)."""
        providers = [self._ai, self._talking_head]
        return next((p for p in providers if p is not None and p.name is name), None)


def unavailable_reason(provider: VideoProvider | AmbienceProvider) -> str | None:
    """Why a provider cannot generate (an unavailable stand-in), or None."""
    if isinstance(provider, UnavailableVideoProvider | UnavailableAmbienceProvider):
        return provider.reason
    return None


def is_platform_ambience(name: AmbienceProviderName) -> bool:
    """The foley engine on RunPod (M31) and ElevenLabs Sound Effects (M31b) are platform
    engines, the placeholder is not."""
    return name in (AmbienceProviderName.runpod_foley, AmbienceProviderName.elevenlabs_sfx)


def is_commercial_ambience(name: AmbienceProviderName) -> bool:
    """M31b: MMAudio's weights are licensed for non-commercial use only; ElevenLabs' paid
    output (inside a video) and the placeholder's noise are not restricted."""
    return name is not AmbienceProviderName.runpod_foley


def ambience_needs_prompt(name: AmbienceProviderName) -> bool:
    """M31b: ElevenLabs makes the sound from the scene's sound description alone (MMAudio
    and the placeholder work from the clip)."""
    return name is AmbienceProviderName.elevenlabs_sfx


def ambience_max_clip_ms(name: AmbienceProviderName) -> int:
    """The longest clip a sound is made for: MMAudio's limit (M31), or ElevenLabs' (M31b,
    looped beyond one generation)."""
    if name is AmbienceProviderName.elevenlabs_sfx:
        return SFX_MAX_CLIP_MS
    return FOLEY_MAX_DURATION_MS
