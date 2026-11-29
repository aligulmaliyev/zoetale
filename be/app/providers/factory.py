"""The only place providers are picked and built.

Every provider that calls Gemini is built with an explicit key (M22): the key of the user
who owns the work (decrypted for one job), or in development the server's own key. Built
without a key, a Gemini provider is an `Unavailable...` stand-in: it keeps what needs no
call (voice lists, prices) and fails every paid call with the reason. Video (M27: Veo
removed) is never paid with a user's key: placeholder clips are free, Wan 2.2 and the
lip-sync talking head run on the platform's RunPod endpoints.
"""

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Literal

from pydantic import SecretStr

from app.config import Settings
from app.db.enums import (
    AmbienceProviderName,
    TtsProviderName,
    VideoProviderName,
    VideoResolution,
)
from app.errors import ProviderPermanentError
from app.providers.base import (
    DEFAULT_WORDS_PER_SECOND,
    AmbienceProvider,
    AmbienceRequest,
    AspectRatio,
    CastMember,
    CharacterBrief,
    CharacterDraft,
    ClipReview,
    ClipReviewScene,
    ComputeUsage,
    DesignDescription,
    DetectedRegions,
    EmailSender,
    EpisodeRecap,
    GeneratedAmbience,
    GeneratedEpisodeScript,
    GeneratedImage,
    GeneratedImagePrompts,
    GeneratedMotionPrompt,
    GeneratedMusic,
    GeneratedPublishKit,
    GeneratedScript,
    GeneratedVideo,
    IdentityProvider,
    ImageProvider,
    ImageReview,
    ImageReviewScene,
    KeyValidator,
    MotionScene,
    MusicProvider,
    ObjectStorage,
    OutlineBrief,
    RegionScene,
    RewrittenScene,
    RunpodBalanceReader,
    SceneToRewrite,
    ScriptBrief,
    SpeechCheckRequest,
    SpeechTranscript,
    StoryOutline,
    SynthesizedAudio,
    TextProvider,
    TtsProvider,
    VideoCapabilities,
    VideoPollResult,
    VideoProvider,
    VideoRequest,
    Voice,
    VoiceDesigner,
    VoiceProfile,
    VoiceSuggestions,
)
from app.providers.elevenlabs_sfx import ElevenLabsSfxProvider
from app.providers.elevenlabs_tts import ElevenLabsTtsProvider
from app.providers.gemini_image import GeminiImageProvider
from app.providers.gemini_keys import GeminiKeyValidator
from app.providers.gemini_music import GeminiMusicProvider
from app.providers.gemini_text import GeminiTextProvider
from app.providers.gemini_tts import GeminiTtsProvider
from app.providers.gemini_voice_design import GeminiVoiceDesigner, UnavailableVoiceDesigner
from app.providers.gemini_voices import is_gemini_voice_id, prebuilt_voices
from app.providers.google_oidc import GoogleIdentityProvider, UnavailableIdentityProvider
from app.providers.object_storage import S3ObjectStorage
from app.providers.placeholder_ambience import PlaceholderAmbienceProvider
from app.providers.placeholder_image import PlaceholderImageProvider
from app.providers.placeholder_music import PLACEHOLDER_MUSIC_MODEL, PlaceholderMusicProvider
from app.providers.placeholder_text import PlaceholderTextProvider
from app.providers.placeholder_tts import (
    PlaceholderElevenLabsTtsProvider,
    PlaceholderTtsProvider,
)
from app.providers.placeholder_video import PlaceholderVideoProvider
from app.providers.runpod_client import RunPodClient
from app.providers.runpod_foley import RunPodFoleyProvider
from app.providers.runpod_video import (
    RunPodVideoProvider,
    runpod_capabilities,
    runpod_endpoint,
)

if TYPE_CHECKING:
    from app.email.dispatcher import EmailDispatcher
    from app.providers.billing import BillingProvider


Engine = Literal["text", "image", "tts", "voice_design", "music"]
ENGINES: tuple[Engine, ...] = ("text", "image", "tts", "voice_design", "music")
MISSING_KEY_REASON = "Gemini is not set up on this server (no GEMINI_API_KEY)."


def is_real_engine(settings: Settings, engine: Engine) -> bool:
    """Whether `engine` calls Gemini (paid) with these settings; placeholders do not."""
    match engine:
        case "text":
            return settings.text_provider == "gemini"
        case "image":
            return settings.image_provider == "gemini"
        case "tts":
            return settings.tts_provider == "gemini"
        case "voice_design":
            return True
        case "music":
            return settings.music_provider == "gemini"


def server_key(settings: Settings) -> SecretStr:
    """M42: the platform's Gemini key, which pays for every user's work (production refuses
    to start without it)."""
    return settings.gemini_api_key


def _has(api_key: SecretStr) -> bool:
    return bool(api_key.get_secret_value())


def create_text_provider(settings: Settings, api_key: SecretStr) -> TextProvider:
    """TEXT_PROVIDER, paid with `api_key`."""
    match settings.text_provider:
        case "placeholder":
            return PlaceholderTextProvider()
        case "gemini" if not _has(api_key):
            return UnavailableTextProvider(MISSING_KEY_REASON)
        case "gemini":
            return GeminiTextProvider.from_settings(settings, api_key)


def create_image_provider(settings: Settings, api_key: SecretStr) -> ImageProvider:
    """IMAGE_PROVIDER, paid with `api_key`."""
    match settings.image_provider:
        case "placeholder":
            return PlaceholderImageProvider()
        case "gemini" if not _has(api_key):
            return UnavailableImageProvider(MISSING_KEY_REASON)
        case "gemini":
            return GeminiImageProvider.from_settings(settings, api_key)


class UnavailableTextProvider:
    """A Gemini text provider without a key; every call fails with the reason."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def generate_script(
        self,
        *,
        topic: str,
        language: str,
        scene_count: int,
        target_duration_seconds: int,
        source_text: str | None = None,
        words_per_second: float = DEFAULT_WORDS_PER_SECOND,
        outline: StoryOutline | None = None,
        cast: Sequence[CastMember] = (),
    ) -> GeneratedScript:
        raise self._error()

    async def write_outline(self, *, brief: OutlineBrief) -> StoryOutline:
        raise self._error()

    async def review_script(self, *, draft: GeneratedScript, brief: ScriptBrief) -> GeneratedScript:
        raise self._error()

    async def review_episode_script(
        self, *, draft: GeneratedEpisodeScript, brief: ScriptBrief
    ) -> GeneratedEpisodeScript:
        raise self._error()

    async def review_scene_image(self, *, scene: ImageReviewScene) -> ImageReview:
        raise self._error()

    async def transcribe_speech(self, *, request: SpeechCheckRequest) -> SpeechTranscript:
        raise self._error()

    async def review_clip(self, *, scene: ClipReviewScene) -> ClipReview:
        raise self._error()

    async def write_image_prompts(
        self,
        *,
        narrations: Sequence[str],
        topic: str,
        language: str,
        cast: Sequence[CastMember] = (),
    ) -> GeneratedImagePrompts:
        raise self._error()

    async def write_publish_kit(
        self, *, title: str, topic: str, language: str, scenes: Sequence[str]
    ) -> GeneratedPublishKit:
        raise self._error()

    async def translate_texts(
        self, *, texts: Sequence[str], source_language: str, target_language: str
    ) -> list[str]:
        raise self._error()

    async def english_image_texts(self, *, texts: Sequence[str], names: Sequence[str]) -> list[str]:
        raise self._error()

    async def describe_character_design(
        self, *, name: str, design: GeneratedImage
    ) -> DesignDescription:
        raise self._error()

    async def generate_episode_script(
        self,
        *,
        topic: str,
        language: str,
        scene_count: int,
        target_duration_seconds: int,
        cast: Sequence[CastMember],
        world_description: str,
        tone: str,
        target_audience: str,
        previously: Sequence[EpisodeRecap] = (),
        source_text: str | None = None,
        words_per_second: float = DEFAULT_WORDS_PER_SECOND,
        outline: StoryOutline | None = None,
    ) -> GeneratedEpisodeScript:
        raise self._error()

    async def rewrite_scene(self, *, scene: SceneToRewrite, instruction: str) -> RewrittenScene:
        raise self._error()

    async def draft_character(
        self,
        *,
        phrase: str,
        language: str,
        world_description: str,
        tone: str,
        target_audience: str,
        style_prompt: str,
        existing: Sequence[CastMember],
    ) -> CharacterDraft:
        raise self._error()

    async def write_motion_prompt(self, *, scene: MotionScene) -> GeneratedMotionPrompt:
        raise self._error()

    async def detect_character_regions(self, *, scene: RegionScene) -> DetectedRegions:
        raise self._error()

    async def describe_character_photos(
        self,
        *,
        name: str,
        photos: Sequence[GeneratedImage],
        language: str,
        style_prompt: str,
        existing: Sequence[CastMember],
    ) -> CharacterDraft:
        raise self._error()

    async def suggest_voices(
        self,
        *,
        character: CharacterBrief,
        language: str,
        tone: str,
        target_audience: str,
        voices: Sequence[VoiceProfile],
        count: int,
        sample_max_chars: int,
    ) -> VoiceSuggestions:
        raise self._error()

    def _error(self) -> ProviderPermanentError:
        return ProviderPermanentError(self.reason, {"provider": "gemini"})


class UnavailableImageProvider:
    """A Gemini image provider without a key; every call fails with the reason."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        raise ProviderPermanentError(self.reason, {"provider": "gemini"})


def create_key_validator(settings: Settings) -> KeyValidator:
    """The only place that builds the API key check (a free Gemini call)."""
    return GeminiKeyValidator(
        timeout_seconds=settings.gemini_key_validation_timeout_seconds,
        max_attempts=settings.provider_max_attempts,
    )


def create_identity_provider(settings: Settings) -> IdentityProvider:
    """The only place that builds the sign-in provider (Google OIDC)."""
    if (
        not settings.google_oauth_client_id
        or not settings.google_oauth_client_secret.get_secret_value()
    ):
        return UnavailableIdentityProvider("Google sign-in is not configured.")
    return GoogleIdentityProvider.from_settings(settings)


def music_model_name(settings: Settings) -> str:
    """The model generated tracks are made with (the placeholder's name without Lyria)."""
    if settings.music_provider == "gemini":
        return settings.gemini_music_model
    return PLACEHOLDER_MUSIC_MODEL


def create_music_provider(settings: Settings, api_key: SecretStr) -> MusicProvider:
    """MUSIC_PROVIDER, paid with `api_key`; without one an `UnavailableMusicProvider`."""
    match settings.music_provider:
        case "placeholder":
            return PlaceholderMusicProvider()
        case "gemini" if not _has(api_key):
            return UnavailableMusicProvider(settings.gemini_music_model, MISSING_KEY_REASON)
        case "gemini":
            return GeminiMusicProvider.from_settings(settings, api_key)


class UnavailableMusicProvider:
    """Stands in for a music provider that cannot be used: its price is still known
    (estimates work); generating fails with the reason."""

    def __init__(self, model: str, reason: str) -> None:
        self._model = model
        self.reason = reason

    @property
    def model(self) -> str:
        return self._model

    async def generate(self, *, prompt: str) -> GeneratedMusic:
        raise ProviderPermanentError(self.reason, {"provider": "gemini"})


def create_video_provider(settings: Settings, *, storage: ObjectStorage | None) -> VideoProvider:
    """The AI clip engine, VIDEO_PROVIDER (M27): free placeholder clips drawn with ffmpeg
    (development and tests), or Wan 2.2 on the platform's RunPod endpoint."""
    match settings.video_provider:
        case "placeholder":
            return PlaceholderVideoProvider()
        case "runpod_wan":
            return create_runpod_video_provider(
                settings, VideoProviderName.runpod_wan, storage=storage
            )


ELEVENLABS_SFX_NOT_CONFIGURED_REASON = (
    "ElevenLabs is not set up on this server (ELEVENLABS_API_KEY)."
)
RUNPOD_NOT_CONFIGURED_REASON = (
    "This server has no RunPod endpoint for it (RUNPOD_API_KEY, the endpoint ID, and "
    "OBJECT_STORAGE_* are needed)."
)


def create_object_storage(settings: Settings) -> ObjectStorage | None:
    """OBJECT_STORAGE_* (Cloudflare R2), or None when not configured."""
    if not settings.is_object_storage_configured:
        return None
    return S3ObjectStorage.from_settings(settings)


def create_runpod_video_provider(
    settings: Settings, name: VideoProviderName, *, storage: ObjectStorage | None
) -> VideoProvider:
    """A platform engine (M25) on our own RunPod endpoint, paid with the platform's
    RUNPOD_API_KEY, never a user's key. Without its endpoint, the key, or object storage an
    `UnavailableVideoProvider` that still plans and estimates like it."""
    capabilities = runpod_capabilities(settings, name)
    endpoint_id = runpod_endpoint(settings, name)
    if not (endpoint_id and settings.runpod_api_key.get_secret_value() and storage):
        return UnavailableVideoProvider(
            name, RUNPOD_NOT_CONFIGURED_REASON, capabilities=lambda _resolution: capabilities
        )
    return RunPodVideoProvider(
        name,
        client=RunPodClient(
            settings.runpod_api_key,
            timeout_seconds=settings.runpod_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
        ),
        storage=storage,
        endpoint_id=endpoint_id,
        capabilities=capabilities,
        gpu_seconds_per_output_second=settings.runpod_estimate_gpu_seconds_by_length.get(
            name.value,
            settings.runpod_estimate_gpu_seconds_per_output_second.get(name.value, 0.0),
        ),
        operation_timeout_seconds=settings.video_operation_timeout_seconds,
        tuning=settings.runpod_tuning.for_engine(name),
        finish=settings.runpod_finish.for_engine(name),
    )


def create_ambience_provider(
    settings: Settings, *, storage: ObjectStorage | None
) -> AmbienceProvider | None:
    """A clip's sound (M31), AMBIENCE_PROVIDER: none (`off`, the default), the free
    placeholder, MMAudio on the platform's foley endpoint (a platform engine, paid with
    RUNPOD_API_KEY; an unavailable stand-in without its endpoint, the key, or object
    storage; non-commercial weights), or (M31b) ElevenLabs Sound Effects (a platform
    engine, paid with ELEVENLABS_API_KEY; an unavailable stand-in without it)."""
    match settings.ambience_provider:
        case "off":
            return None
        case "placeholder":
            return PlaceholderAmbienceProvider()
        case "runpod_foley":
            endpoint_id = settings.runpod_endpoint_foley
            if not (endpoint_id and settings.runpod_api_key.get_secret_value() and storage):
                return UnavailableAmbienceProvider(
                    RUNPOD_NOT_CONFIGURED_REASON,
                    name=AmbienceProviderName.runpod_foley,
                    model=settings.runpod_model_foley,
                )
            return RunPodFoleyProvider(
                client=RunPodClient(
                    settings.runpod_api_key,
                    timeout_seconds=settings.runpod_timeout_seconds,
                    max_attempts=settings.provider_max_attempts,
                ),
                storage=storage,
                endpoint_id=endpoint_id,
                model=settings.runpod_model_foley,
                gpu_seconds_per_output_second=settings.runpod_estimate_gpu_seconds_per_output_second.get(
                    AmbienceProviderName.runpod_foley.value, 0.0
                ),
                operation_timeout_seconds=settings.video_operation_timeout_seconds,
            )
        case "elevenlabs_sfx":
            if not settings.elevenlabs_api_key.get_secret_value():
                return UnavailableAmbienceProvider(
                    ELEVENLABS_SFX_NOT_CONFIGURED_REASON,
                    name=AmbienceProviderName.elevenlabs_sfx,
                    model=settings.elevenlabs_sfx_model,
                )
            return ElevenLabsSfxProvider.from_settings(settings)


class UnavailableAmbienceProvider:
    """Stands in for a sound engine when this server cannot call it (M31; M31b also
    ElevenLabs): it prices like the real one; starting fails with the reason (nothing
    started)."""

    def __init__(self, reason: str, *, name: AmbienceProviderName, model: str) -> None:
        self.reason = reason
        self._name = name
        self._model = model

    @property
    def name(self) -> AmbienceProviderName:
        return self._name

    @property
    def model(self) -> str:
        return self._model

    async def start(self, request: AmbienceRequest) -> str:
        raise self._error()

    async def poll(self, operation_name: str) -> VideoPollResult:
        raise self._error()

    async def download(self, operation_name: str) -> GeneratedAmbience:
        raise self._error()

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        return None

    def _error(self) -> ProviderPermanentError:
        return ProviderPermanentError(
            f"The sound engine is not available: {self.reason}",
            {"provider": self._name.value, "nothing_started": True},
        )


class UnavailableVideoProvider:
    """Stands in for a video engine that cannot be called (a RunPod engine this server has
    no endpoint for). It plans clips like the real one (same model and segment lengths);
    starting, polling, or downloading one fails with the reason."""

    def __init__(
        self,
        name: VideoProviderName,
        reason: str,
        *,
        capabilities: Callable[[VideoResolution], VideoCapabilities],
    ) -> None:
        self._name = name
        self.reason = reason
        self._capabilities = capabilities

    @property
    def name(self) -> VideoProviderName:
        return self._name

    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities:
        return self._capabilities(resolution)

    async def start(self, request: VideoRequest) -> str:
        raise self._error()

    async def poll(self, operation_name: str) -> VideoPollResult:
        raise self._error()

    async def download(self, operation_name: str) -> GeneratedVideo:
        raise self._error()

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        return None

    def _error(self) -> ProviderPermanentError:
        return ProviderPermanentError(
            f"The video provider '{self._name}' is not available: {self.reason}",
            {"provider": str(self._name), "nothing_started": True},
        )


def create_voice_designer(settings: Settings, api_key: SecretStr) -> VoiceDesigner:
    """Voice Design (always Gemini), with `api_key`; without one an
    `UnavailableVoiceDesigner` that fails every call with the reason."""
    if not _has(api_key):
        return UnavailableVoiceDesigner(MISSING_KEY_REASON)
    return GeminiVoiceDesigner.from_settings(settings, api_key)


ELEVENLABS_OFF_REASON = "ElevenLabs voices are not set up on this server (ELEVENLABS_ENGINE)."


def tts_configuration_problem(name: TtsProviderName, settings: Settings) -> str | None:
    """A server setting that keeps a TTS provider from working, whoever asks."""
    match name:
        case TtsProviderName.gemini:
            if settings.tts_provider == "gemini" and not settings.gemini_tts_model:
                return "GEMINI_TTS_MODEL is not set."
            return None
        case TtsProviderName.elevenlabs:
            if settings.elevenlabs_engine == "off":
                return ELEVENLABS_OFF_REASON
            if settings.elevenlabs_engine == "elevenlabs":
                if not settings.elevenlabs_api_key.get_secret_value():
                    return "ELEVENLABS_API_KEY is not set."
                if not settings.elevenlabs_tts_model:
                    return "ELEVENLABS_TTS_MODEL is not set."
            return None


def is_platform_tts(name: TtsProviderName) -> bool:
    """M28: ElevenLabs is paid by the platform's key; Gemini by the user's."""
    return name is TtsProviderName.elevenlabs


def create_tts_provider(
    name: TtsProviderName, settings: Settings, api_key: SecretStr
) -> TtsProvider:
    """TTS_PROVIDER picks the engine behind the Gemini voices: `placeholder` (silent audio)
    or `gemini`, paid with `api_key`. Without a key (or with a configuration problem) an
    `UnavailableTtsProvider` that still lists and checks the voices. M28: ELEVENLABS_ENGINE
    picks the one behind ElevenLabs voices (`placeholder` or `elevenlabs`, paid with the
    platform's ELEVENLABS_API_KEY whatever `api_key` is; `off`: unavailable)."""
    problem = tts_configuration_problem(name, settings)
    if problem is not None:
        return UnavailableTtsProvider(name, problem, can_list_voices=False)
    match name:
        case TtsProviderName.gemini:
            if settings.tts_provider == "placeholder":
                return PlaceholderTtsProvider.from_settings(settings)
            if not _has(api_key):
                return UnavailableTtsProvider(name, MISSING_KEY_REASON, can_list_voices=True)
            return GeminiTtsProvider.from_settings(settings, api_key)
        case TtsProviderName.elevenlabs:
            if settings.elevenlabs_engine == "placeholder":
                return PlaceholderElevenLabsTtsProvider.from_settings(settings)
            return ElevenLabsTtsProvider.from_settings(settings)


class UnavailableTtsProvider:
    """Stands in for a TTS provider that cannot speak now. Without a key it still lists
    and checks the Gemini voices (static data, so projects and characters can be set up
    before a key exists); speaking fails with the reason."""

    def __init__(self, name: TtsProviderName, reason: str, *, can_list_voices: bool) -> None:
        self.name = name
        self.reason = reason
        self.can_list_voices = can_list_voices

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        raise self._error()

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        if not self.can_list_voices:
            raise self._error()
        return prebuilt_voices(language)

    def is_valid_voice(self, voice: str) -> bool:
        return self.can_list_voices and is_gemini_voice_id(voice)

    def _error(self) -> ProviderPermanentError:
        return ProviderPermanentError(
            f"TTS provider '{self.name}' is not available: {self.reason}",
            {"provider": str(self.name)},
        )


def create_billing_provider(settings: Settings) -> "BillingProvider | None":
    """M42: BILLING_PROVIDER (the fake one in development and tests; Paddle in
    production). M48: None for `off` (payments switched off until Paddle is ready)."""
    from app.providers.billing import FakeBillingProvider
    from app.providers.paddle_billing import PaddleBillingProvider

    if settings.billing_provider == "off":
        return None
    if settings.billing_provider == "paddle":
        return PaddleBillingProvider(
            api_key=settings.paddle_api_key.get_secret_value(),
            webhook_secret=settings.paddle_webhook_secret.get_secret_value(),
            client_token=settings.paddle_client_token,
            environment=settings.paddle_environment,
            timeout_seconds=settings.paddle_timeout_seconds,
            app_base_url=settings.public_base_url,
        )
    return FakeBillingProvider(
        webhook_secret=settings.fake_billing_webhook_secret.get_secret_value(),
        app_base_url=settings.public_base_url,
    )


def create_email_dispatcher(settings: Settings) -> "EmailDispatcher":
    """M50: EMAIL_PROVIDER (the placeholder by default: logs, sends nothing; Resend with the
    platform's `RESEND_API_KEY`), behind the shared rate limit and retries."""
    from app.email.dispatcher import EmailDispatcher
    from app.providers.placeholder_email import PlaceholderEmailSender
    from app.providers.resend_email import ResendEmailSender

    sender: EmailSender
    if settings.email_provider == "resend" and settings.resend_api_key.get_secret_value():
        sender = ResendEmailSender(
            api_key=settings.resend_api_key, timeout_seconds=settings.resend_timeout_seconds
        )
    else:
        sender = PlaceholderEmailSender()
    return EmailDispatcher(sender, rate_per_second=settings.email_rate_per_second)


def create_runpod_balance_reader(settings: Settings) -> RunpodBalanceReader | None:
    """M50: the platform RunPod account's balance for the admin digest and alert; None
    without `RUNPOD_API_KEY`."""
    from app.providers.runpod_balance import HttpRunpodBalanceReader

    if not settings.runpod_api_key.get_secret_value():
        return None
    return HttpRunpodBalanceReader(
        api_key=settings.runpod_api_key, timeout_seconds=settings.runpod_timeout_seconds
    )
