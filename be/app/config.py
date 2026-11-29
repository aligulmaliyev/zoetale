from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.db.enums import UserRole, VideoProviderName, VideoResolution
from app.security.envelope import MasterKeys

_REPO_ROOT = Path(__file__).resolve().parent.parent

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
AppEnv = Literal["development", "production"]
# "minimal" exists in the API but is not supported by gemini-3.8-flash.
ThinkingLevel = Literal["low", "medium", "high"]
ImageProviderName = Literal["placeholder", "gemini"]
TextProviderName = Literal["placeholder", "gemini"]
TtsEngineName = Literal["placeholder", "gemini"]
# M28: the engine behind ElevenLabs voices; `off` keeps the provider out of the app.
ElevenLabsEngineName = Literal["off", "placeholder", "elevenlabs"]
# The AI clip engine (M27): free placeholder clips, or Wan 2.2 on the platform's RunPod.
VideoProviderSetting = Literal["placeholder", "runpod_wan"]
# M31: who makes a clip's sound: nobody, the free placeholder, MMAudio on the platform's
# own RunPod endpoint (non-commercial weights), or M31b ElevenLabs Sound Effects.
AmbienceProviderSetting = Literal["off", "placeholder", "runpod_foley", "elevenlabs_sfx"]
MusicProviderSetting = Literal["placeholder", "gemini"]
# USD per 1M tokens per Gemini model: `input`, `output` (text and thinking), and optional
# per-modality output prices (`output_image`, `output_audio`).
GeminiPriceTable = dict[str, dict[str, float]]

# Verified on the Gemini API pricing page on 2026-09-30 (paid tier, prices until 2026-12-31).
DEFAULT_GEMINI_PRICES: GeminiPriceTable = {
    "gemini-3.8-flash": {"input": 0.75, "output": 3.75},
    "gemini-3.1-flash-image": {"input": 0.50, "output": 3.00, "output_image": 60.00},
    "gemini-3.8-flash-tts": {"input": 0.50, "output": 9.00, "output_audio": 9.00},
    "gemini-3.8-flash-lite-tts": {"input": 0.50, "output": 6.00, "output_audio": 6.00},
    # Lyria: a price per generated clip or song (paid tier only; verified 2026-09-30).
    "lyria-3-clip-preview": {"per_request": 0.04},
    "lyria-3.5": {"per_request": 0.08},
}
GeminiImageSize = Literal["512", "1K", "2K", "4K"]

# M25: RunPod Serverless bills the GPU per second, from a worker's start until it stops
# (cold start, execution, idle timeout). The pricing page lists one rate per GPU, $1.34/h
# for the RTX 4090 (24 GB) group (verified 2026-11-16).
DEFAULT_RUNPOD_GPU_PRICE_USD_PER_SECOND = 0.00037
# GPU seconds per second of generated clip, by engine (calibrated by hand; estimates only).
DEFAULT_RUNPOD_GPU_SECONDS_PER_OUTPUT_SECOND: dict[str, float] = {
    VideoProviderName.runpod_wan.value: 10.0,
    VideoProviderName.runpod_talking_head.value: 15.0,
    # M31: MMAudio (a clip's sound), per second of clip.
    "runpod_foley": 4.0,
}


class GpuLengthFactor(BaseModel):
    """M36: GPU seconds per output second of one segment as `base + per_second x seconds`,
    fitted on the ledger: the fixed part (loading, encoding) weighs more on short clips."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    base: float = Field(ge=0)
    per_second: float = Field(ge=0)

    def factor(self, seconds: float) -> float:
        return self.base + self.per_second * max(seconds, 0.0)


# M36: fitted on the dev ledger (2026-11-19) with a 10 % margin
# (plans/milestones/M36/M36-decisions.md A4).
# An engine named here wins over its flat factor above.
DEFAULT_RUNPOD_GPU_SECONDS_BY_LENGTH: dict[str, GpuLengthFactor] = {
    VideoProviderName.runpod_wan.value: GpuLengthFactor(base=38.0, per_second=2.5),
    VideoProviderName.runpod_talking_head.value: GpuLengthFactor(base=22.0, per_second=8.0),
}
# M30: the RunPod worker's speed settings, sent as `input.tuning` (`runpod-worker/
# workflows.py` checks the same keys and values). Unset keys keep the worker's defaults,
# which are the settings before M30; an engine without an entry sends no tuning.
TALKING_HEAD_MAX_BLOCK_SWAP = 40


# M35a: the worker's range of the Wan high-noise LoRA strength.
WAN_LORA_STRENGTH_MIN = 0.25
WAN_LORA_STRENGTH_MAX = 1.0


class TalkingHeadTuning(BaseModel):
    """InfiniteTalk: model files (GGUF Q8 or fp8 scaled), attention, transformer blocks
    kept off the GPU (0: none), sampler steps, and torch.compile."""

    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())

    model_format: Literal["gguf_q8", "fp8_scaled"] | None = None
    attention: Literal["sdpa", "sageattn"] | None = None
    block_swap: int | None = Field(default=None, ge=0, le=TALKING_HEAD_MAX_BLOCK_SWAP)
    steps: Literal[4, 6] | None = None
    torch_compile: bool | None = None

    @field_validator("model_format", mode="before")
    @classmethod
    def _no_fp8_fast(cls, value: object) -> object:
        """fp8 matmul does not work on the worker (M30 benchmark round 2, 2026-11-18: with
        the LoRA merged, as the wrapper requires, ComfyUI did not start); the worker refuses
        it too (docs/runpod.md §8)."""
        if value == "fp8_scaled_fast":
            raise ValueError(
                "fp8_scaled_fast does not work on the worker (M30 benchmark round 2: "
                "ComfyUI did not start with it); use fp8_scaled."
            )
        return value


class WanTuning(BaseModel):
    """Wan 2.2 (`torch_compile` is refused; false is the default). M35a, livelier motion
    (docs/runpod.md §8.4): the high-noise Lightning LoRA's strength, and 2 first steps of
    the high-noise expert without the LoRA at cfg 3.5. Left out: the template's workflow."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    torch_compile: bool | None = None
    high_noise_lora_strength: float | None = Field(
        default=None, ge=WAN_LORA_STRENGTH_MIN, le=WAN_LORA_STRENGTH_MAX
    )
    base_steps: Literal[0, 2] | None = None

    @field_validator("high_noise_lora_strength", "base_steps", mode="before")
    @classmethod
    def _no_bool(cls, value: object) -> object:
        """`true` is not a number here (the worker refuses it too)."""
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false.")
        return value

    @field_validator("torch_compile")
    @classmethod
    def _no_compile(cls, value: bool | None) -> bool | None:
        """torch.compile of Wan's experts does not work on the worker (M30 benchmark round
        3, 2026-11-18: it traced into a custom kernel and failed); the worker refuses it too
        (docs/runpod.md §8)."""
        if value:
            raise ValueError(
                "torch_compile does not work for runpod_wan on the worker (M30 benchmark "
                "round 3: it failed tracing into a custom kernel); leave it out."
            )
        return value


class RunPodTuning(BaseModel):
    """`RUNPOD_TUNING`, by engine (a typo stops the server instead of failing a paid job)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    runpod_wan: WanTuning | None = None
    runpod_talking_head: TalkingHeadTuning | None = None

    def for_engine(self, name: VideoProviderName) -> dict[str, object] | None:
        """The worker's `tuning` for this engine, or None to send none."""
        entry: BaseModel | None = {
            VideoProviderName.runpod_wan: self.runpod_wan,
            VideoProviderName.runpod_talking_head: self.runpod_talking_head,
        }.get(name)
        values = entry.model_dump(exclude_none=True) if entry is not None else {}
        return values or None


class WanFinish(BaseModel):
    """M31: Wan 2.2's finishing: RIFE frame interpolation (16 -> 32 fps)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    interpolate: bool | None = None


class TalkingHeadFinish(BaseModel):
    """M31: InfiniteTalk's finishing: RIFE (25 -> 50 fps) and a 2x upscale (480p -> 960p;
    dropped for a clip longer than `FINISH_MAX_UPSCALE_MS`, 12 s, in `runpod_video`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    interpolate: bool | None = None
    upscale: bool | None = None


class RunPodFinish(BaseModel):
    """`RUNPOD_FINISH`, by engine (M31): what the worker does to the frames after generating
    them; an engine without an entry sends nothing (the frames as generated)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    runpod_wan: WanFinish | None = None
    runpod_talking_head: TalkingHeadFinish | None = None

    def for_engine(self, name: VideoProviderName) -> dict[str, object] | None:
        """The worker's `finish` for this engine (only the options that are on), or None."""
        entry: BaseModel | None = {
            VideoProviderName.runpod_wan: self.runpod_wan,
            VideoProviderName.runpod_talking_head: self.runpod_talking_head,
        }.get(name)
        values = entry.model_dump(exclude_none=True) if entry is not None else {}
        enabled = {key: value for key, value in values.items() if value}
        return enabled or None


# Cloudflare R2 presigned URLs last from 1 second to 7 days (verified 2026-11-16).
PRESIGN_MAX_TTL_SECONDS = 7 * 24 * 3600


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # M48: the release this server runs (`x.y` from its release branch, baked into the
    # image); `dev` elsewhere. Shown by /health and in the start-up log line.
    app_version: str = "dev"
    # Accounts (M21): the environment, Google sign-in, sessions, and who may sign in.
    app_env: AppEnv = "development"
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    # Where the browser reaches the app (the API is under `/api`); the OAuth redirect URI
    # and the sign-in redirects are built from it.
    public_base_url: str = "http://localhost:3000"
    # Signs the short-lived OAuth state cookie; required in production.
    session_secret: SecretStr = SecretStr("")
    # Who may sign in. Empty means nobody (besides INITIAL_ADMIN_EMAIL), never everyone;
    # ALLOW_ALL_EMAILS opens sign-in to every verified Google account (refused in production).
    allowed_emails: Annotated[list[str], NoDecode] = []
    allow_all_emails: bool = False
    initial_admin_email: str = ""
    # Development only: sign in by email without Google (refused in production).
    dev_login_enabled: bool = False
    session_max_age_days: int = Field(default=30, ge=1, le=365)
    session_idle_days: int = Field(default=7, ge=1, le=365)
    # M38: the admin panel's own origin (its dev server: port 3001); its sessions last at
    # most ADMIN_SESSION_MAX_AGE_HOURS and end after ADMIN_SESSION_IDLE_MINUTES without use.
    admin_public_base_url: str = "http://localhost:3001"
    admin_session_max_age_hours: int = Field(default=12, ge=1, le=24 * 30)
    admin_session_idle_minutes: int = Field(default=60, ge=5, le=24 * 60)
    # M40: an admin must turn on an authenticator code (TOTP) before using the panel. Unset
    # (or empty) means true in production and false in development; production refuses an
    # explicit false (`requires_admin_totp`).
    admin_require_totp: bool | None = None
    # M38: requests for access (landing page) one client address may send per hour.
    waitlist_max_per_hour: int = Field(default=5, ge=1, le=1000)
    # M47: new accounts one client network may make per hour (signing in to an existing
    # account never counts).
    signup_max_per_hour: int = Field(default=10, ge=1, le=10_000)
    # M38 (M23): per-user limits (an admin may set others per user): jobs running at once,
    # video operations at once, and the storage quota in bytes.
    user_job_concurrency: int = Field(default=2, ge=1, le=50)
    user_video_concurrency: int = Field(default=2, ge=1, le=50)
    user_storage_quota_bytes: int = Field(default=10 * 1024**3, ge=0)
    # M42: the platform's Gemini key; it pays for every user's Gemini work (customers pay
    # the platform with credits). Required in production.
    gemini_api_key: SecretStr = SecretStr("")
    # M42: plans and credits. Who takes the money (`fake` in development and tests only;
    # production refuses it; M48 `off`: nothing is sold, checkout answers 503), what one
    # credit is worth to the platform, the credits a minute of video is shown as, the flat
    # credits of a Voice Design voice (its price is unknown), and the days a past-due
    # subscription keeps its plan.
    billing_provider: Literal["off", "fake", "paddle"] = "fake"
    credit_cost_usd: Decimal = Field(default=Decimal("0.004"), gt=0)
    credits_per_video_minute: int = Field(default=500, ge=1)
    voice_design_credits: int = Field(default=25, ge=0)
    billing_grace_days: int = Field(default=7, ge=0, le=60)
    # Signs the fake provider's webhooks (any random string; development and tests).
    fake_billing_webhook_secret: SecretStr = SecretStr("fake-billing-webhook-secret")
    # Paddle Billing (M42 C7): API key, webhook secret, environment, client-side token.
    paddle_api_key: SecretStr = SecretStr("")
    paddle_webhook_secret: SecretStr = SecretStr("")
    paddle_environment: Literal["sandbox", "production"] = "sandbox"
    paddle_client_token: str = ""
    paddle_timeout_seconds: float = Field(default=20, gt=0, le=120)
    # M42 G3: jobs running at once across every user, per provider (the platform's keys
    # share one quota); 0 = no cap.
    gemini_global_concurrency: int = Field(default=8, ge=0, le=500)
    elevenlabs_global_concurrency: int = Field(default=4, ge=0, le=500)
    runpod_global_concurrency: int = Field(default=10, ge=0, le=500)
    # Envelope encryption of users' keys (M22): `id:base64-32-bytes,...` and the id new
    # secrets are wrapped with. Required in production; from the host's secret manager.
    encryption_master_keys: SecretStr = SecretStr("")
    encryption_active_key_id: str = ""
    gemini_text_model: str = ""
    gemini_image_model: str = ""
    gemini_tts_model: str = ""
    gemini_text_thinking_level: ThinkingLevel = "low"
    # M33: the outline, the script, and its review (the rest keep the level above).
    gemini_script_thinking_level: ThinkingLevel = "high"
    gemini_image_size: GeminiImageSize = "1K"
    image_provider: ImageProviderName = "placeholder"
    text_provider: TextProviderName = "placeholder"
    # The engine behind Gemini voices: silent placeholder audio, or real Gemini TTS.
    tts_provider: TtsEngineName = "placeholder"
    # The largest video a user may upload as a scene's clip.
    clip_upload_max_bytes: int = Field(default=200 * 1024 * 1024, gt=0)
    # M28: ElevenLabs voices, a platform engine paid with the platform's key (never a
    # user's): the engine, the key, the model, the timeout of one call, and the price.
    elevenlabs_engine: ElevenLabsEngineName = "off"
    elevenlabs_api_key: SecretStr = SecretStr("")
    elevenlabs_tts_model: str = "eleven_v3"
    elevenlabs_timeout_seconds: float = Field(default=90.0, gt=0)
    # USD per 1,000 characters (v3 / v4 API price, verified 2026-11-18).
    elevenlabs_price_usd_per_1k_chars: float = Field(default=0.08, ge=0)
    # M31b: ElevenLabs Sound Effects as the clip sound engine (`AMBIENCE_PROVIDER=
    # elevenlabs_sfx`, the same key): the model and the USD per second of sound requested
    # (API price $0.12 per minute, verified 2026-11-18).
    elevenlabs_sfx_model: str = "eleven_text_to_sound_v3"
    elevenlabs_sfx_price_usd_per_second: float = Field(default=0.002, ge=0)
    placeholder_tts_chars_per_second: float = Field(default=14.0, gt=0)
    placeholder_tts_min_ms: int = Field(default=1000, ge=1)
    # Voice suggestions: suggested voices per request, longest sample line.
    voice_suggestion_count: int = Field(default=3, ge=1, le=10)
    voice_sample_max_chars: int = Field(default=160, ge=20)
    # Video (Animation stage, M17): the AI clip engine (M27: Veo removed).
    video_provider: VideoProviderSetting = "placeholder"
    default_video_resolution: VideoResolution = VideoResolution.p720
    gemini_prices: GeminiPriceTable = Field(default_factory=lambda: DEFAULT_GEMINI_PRICES)
    video_poll_interval_seconds: float = Field(default=10.0, gt=0)
    video_operation_timeout_seconds: float = Field(default=900.0, gt=0)
    # M35a: operations starting or running at once, whatever the engine; and per RunPod
    # engine (set each to its endpoint's Max workers, so no operation waits in RunPod's
    # queue while our operation timeout runs).
    video_concurrency: int = Field(default=5, ge=1)
    runpod_max_parallel_wan: int = Field(default=5, ge=1)
    runpod_max_parallel_talking_head: int = Field(default=5, ge=1)
    # M37: Normalized Attention Guidance (negative guidance at cfg 1) per RunPod engine.
    runpod_wan_nag: bool = True
    runpod_talking_head_nag: bool = True
    video_max_slowdown: float = Field(default=1.15, ge=1.0, le=2.0)
    video_max_segments_per_scene: int = Field(default=3, ge=1, le=10)
    # M25: platform video engines on our own RunPod Serverless endpoints, paid with the
    # platform's key (never a user's): the key, the endpoint IDs, the timeout of one HTTP
    # call, the GPU price, and how many GPU seconds a second of clip takes, per engine.
    runpod_api_key: SecretStr = SecretStr("")
    runpod_endpoint_wan_i2v: str = ""
    runpod_endpoint_talking_head: str = ""
    # What the endpoints run (recorded on clips and in the cost ledger; model names are
    # never hard-coded): the worker image's Wan workflow and its InfiniteTalk workflow.
    runpod_model_wan_i2v: str = "wan2.2-i2v-a14b-lightning"
    runpod_model_talking_head: str = "infinitetalk-single-480p"
    runpod_timeout_seconds: float = Field(default=30.0, gt=0)
    runpod_gpu_price_usd_per_second: float = Field(
        default=DEFAULT_RUNPOD_GPU_PRICE_USD_PER_SECOND, ge=0
    )
    runpod_estimate_gpu_seconds_per_output_second: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_RUNPOD_GPU_SECONDS_PER_OUTPUT_SECOND)
    )
    # M36: GPU seconds per output second by segment length, per engine (JSON
    # `{"engine": {"base", "per_second"}}`); an engine named here wins over the flat factor.
    runpod_estimate_gpu_seconds_by_length: dict[str, GpuLengthFactor] = Field(
        default_factory=lambda: dict(DEFAULT_RUNPOD_GPU_SECONDS_BY_LENGTH)
    )
    # M30: speed settings of the worker per engine (JSON); empty = the worker's defaults.
    runpod_tuning: RunPodTuning = Field(default_factory=RunPodTuning)
    # M31: finishing per engine (JSON): frame interpolation, the talking head's upscale.
    runpod_finish: RunPodFinish = Field(default_factory=RunPodFinish)
    # M31: a clip's generated sound (foley; MMAudio on its own endpoint, `WORKER_ENGINE=foley`).
    ambience_provider: AmbienceProviderSetting = "off"
    runpod_endpoint_foley: str = ""
    runpod_model_foley: str = "mmaudio-large-44k-v2"
    # Object storage (Cloudflare R2, S3 API) through which RunPod workers receive their
    # inputs and return their clips, as presigned URLs.
    object_storage_endpoint: str = ""
    object_storage_bucket: str = ""
    object_storage_access_key_id: str = ""
    object_storage_secret_access_key: SecretStr = SecretStr("")
    object_storage_presign_ttl_seconds: int = Field(default=3600, ge=1, le=PRESIGN_MAX_TTL_SECONDS)
    # M49 (B): where published media live: `local` (the disk under STORAGE_ROOT, as
    # before) or `r2` (a private bucket, objects under `media/`; STORAGE_ROOT then holds
    # only scratch space, `tmp/`). Files are served as 302 redirects to presigned GETs
    # valid MEDIA_PRESIGN_TTL_SECONDS.
    media_storage: Literal["local", "r2"] = "local"
    media_r2_endpoint: str = ""
    media_r2_bucket: str = ""
    media_r2_access_key_id: str = ""
    media_r2_secret_access_key: SecretStr = SecretStr("")
    media_presign_ttl_seconds: int = Field(default=900, ge=60, le=PRESIGN_MAX_TTL_SECONDS)
    # Who may use the platform engines until paid registration exists.
    platform_engines_allowed_roles: Annotated[list[UserRole], NoDecode] = [UserRole.admin]
    # Background music (M20): the generator, its model (30 s clips by default; `lyria-3.5`
    # makes full songs), upload limits, and how the render mixes it.
    music_provider: MusicProviderSetting = "placeholder"
    gemini_music_model: str = "lyria-3-clip-preview"
    gemini_music_timeout_seconds: float = Field(default=120.0, gt=0)
    music_max_bytes: int = Field(default=25 * 1024 * 1024, ge=1)
    music_max_duration_seconds: int = Field(default=600, ge=1)
    music_intro_max_seconds: int = Field(default=15, ge=1, le=60)
    music_bed_level_db: float = Field(default=-20.0, ge=-60.0, le=0.0)
    music_duck_db: float = Field(default=-10.0, ge=-60.0, le=0.0)
    music_duck_ramp_ms: int = Field(default=300, ge=1, le=3000)
    music_fade_ms: int = Field(default=1500, ge=0, le=10000)
    music_loop_crossfade_ms: int = Field(default=2000, ge=10, le=10000)
    # The narrator's voice when none is given (CLI pipeline).
    gemini_default_narrator_voice: str = "Kore"
    gemini_text_timeout_seconds: float = Field(default=60.0, gt=0)
    # M37: the outline, the script, its review, and own words' image prompts.
    gemini_script_timeout_seconds: float = Field(default=180.0, gt=0)
    gemini_image_timeout_seconds: float = Field(default=120.0, gt=0)
    gemini_tts_timeout_seconds: float = Field(default=90.0, gt=0)
    gemini_voice_design_timeout_seconds: float = Field(default=60.0, gt=0)
    # Checking a user's key (a free call, made while they wait in the request).
    gemini_key_validation_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    # Released Voice Design voices: seconds between deletion sweeps, attempts per voice.
    voice_deletion_interval_seconds: float = Field(default=60.0, gt=0)
    voice_deletion_max_attempts: int = Field(default=5, ge=1)
    # Unused Voice Design candidates older than this are released (then deleted on Google).
    voice_candidate_max_age_days: int = Field(default=7, ge=1)
    # Google keeps at most this many stored voices per project (Voice Design quota).
    voice_design_max_stored_voices: int = Field(default=200, ge=1)
    provider_max_attempts: int = Field(default=3, ge=1)
    database_url: str = "postgresql+asyncpg://app:app@localhost:5432/ai_video_studio"
    test_database_url: str = "postgresql+asyncpg://app:app@localhost:5432/ai_video_studio_test"
    storage_root: Path = Path("./storage")
    # M49 (A): the used share of the disk under STORAGE_ROOT that logs a warning, and the
    # one that also refuses new work that writes files (503 storage_full).
    disk_warn_percent: float = Field(default=80.0, gt=0, lt=100)
    disk_critical_percent: float = Field(default=90.0, gt=0, le=100)
    image_concurrency: int = Field(default=3, ge=1)
    # Character design images sent per episode scene (Nano Banana 2 accepts up to 4).
    image_max_character_references: int = Field(default=4, ge=1)
    # M32: check every generated scene image (issues + the characters' boxes) in one text
    # call; and a second pass over a new script (M33: on by default; one more paid call).
    image_review_enabled: bool = True
    # M33: check every generated speech file: its pitch against the project's other approved
    # speech of the same voice (free), and a transcript against its text (a small paid text
    # call); a pitch further off than this percentage is flagged.
    audio_review_enabled: bool = True
    voice_pitch_threshold_percent: float = Field(default=20.0, gt=0, le=100)
    # M33: check every generated clip (Wan, lip-sync, placeholder) from six of its frames
    # in one small paid text call; it never regenerates a clip.
    clip_review_enabled: bool = True
    script_review_pass: bool = True
    # M29: characters in a user's character library
    library_max_characters: int = Field(default=30, ge=1, le=200)
    # Style reference images per series, and the size limit of one upload.
    series_max_style_images: int = Field(default=3, ge=0)
    style_image_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    # Silence between dialogue lines of the same speaker, and when the speaker changes.
    dialogue_line_gap_ms: int = Field(default=350, ge=0)
    dialogue_speaker_change_gap_ms: int = Field(default=550, ge=0)
    # A clip's own sound under the speech (M19): its level, how much more it is ducked while
    # someone speaks, and the ramp before and after each speech interval.
    ambient_level_db: float = Field(default=-18.0, ge=-60.0, le=0.0)
    ambient_duck_db: float = Field(default=-10.0, ge=-60.0, le=0.0)
    ambient_duck_ramp_ms: int = Field(default=150, ge=1, le=2000)
    # Every generated or uploaded clip sound is stored at this loudness (two-pass loudnorm),
    # so AMBIENT_LEVEL_DB means the same for every source; silence is kept as it is.
    ambience_reference_lufs: float = Field(default=-20.0, ge=-70.0, le=-5.0)
    ambience_reference_true_peak_dbtp: float = Field(default=-2.0, ge=-9.0, le=0.0)
    ambience_reference_range_lu: float = Field(default=20.0, ge=1.0, le=50.0)
    # Loudness of every render and compilation (EBU R128, two-pass loudnorm).
    loudness_target_lufs: float = Field(default=-16.0, ge=-70.0, le=-5.0)
    loudness_true_peak_dbtp: float = Field(default=-1.5, ge=-9.0, le=0.0)
    loudness_range_lu: float = Field(default=11.0, ge=1.0, le=50.0)
    # Series ZIP exports are deleted after this many hours.
    export_max_age_hours: float = Field(default=24.0, gt=0)
    # M50: product emails. Off by default (every queued email ends `skipped`); Studio and
    # Credits mail (activity) can be switched off alone. placeholder logs and sends nothing;
    # resend sends through Resend's HTTP API with the platform's key.
    email_enabled: bool = False
    email_activity_enabled: bool = True
    email_provider: Literal["placeholder", "resend"] = "placeholder"
    resend_api_key: SecretStr = SecretStr("")
    resend_webhook_secret: SecretStr = SecretStr("")
    resend_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    email_domain: str = "example.com"
    email_reply_to: str = "support@example.com"
    # Who gets the daily summary and the alerts (comma-separated); empty = every active admin.
    admin_alert_emails: Annotated[list[str], NoDecode] = []
    email_rate_per_second: float = Field(default=8.0, gt=0, le=10)
    # "Your video is ready" only for a render that took at least this long (queued to done).
    email_ready_min_seconds: int = Field(default=120, ge=0)
    # "Your balance is running low" below this many available credits.
    email_low_balance_credits: int = Field(default=200, ge=0)
    # The logo and coin images; empty = /brand/zoetale-email-*.png on PUBLIC_BASE_URL.
    email_logo_url: str = ""
    email_coin_url: str = ""
    # The backup script's status file (written by a deploy script not included); empty = unknown.
    backup_status_path: str = ""
    job_max_attempts: int = Field(default=3, ge=1)
    job_concurrency: int = Field(default=4, ge=1)
    job_poll_interval_seconds: float = Field(default=1.0, gt=0)
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    log_level: LogLevel = "INFO"

    @field_validator("disk_critical_percent")
    @classmethod
    def _critical_above_warning(cls, value: float, info: ValidationInfo) -> float:
        warn = info.data.get("disk_warn_percent")
        if isinstance(warn, float) and value <= warn:
            raise ValueError("DISK_CRITICAL_PERCENT must be above DISK_WARN_PERCENT.")
        return value

    @field_validator("storage_root")
    @classmethod
    def _resolve_against_repo_root(cls, value: Path) -> Path:
        """Relative paths are anchored at the repo root, so every entry point shares one folder."""
        return value if value.is_absolute() else (_REPO_ROOT / value).resolve()

    @field_validator("video_provider", mode="before")
    @classmethod
    def _no_veo(cls, value: object) -> object:
        """A stale `.env` must not start a server whose AI clips silently changed."""
        if isinstance(value, str) and value.strip().lower() == "gemini":
            raise ValueError("Veo was removed (M27): use runpod_wan or placeholder.")
        return value

    @field_validator("runpod_estimate_gpu_seconds_per_output_second")
    @classmethod
    def _every_engine_has_a_factor(cls, value: dict[str, float]) -> dict[str, float]:
        """An engine left out of the JSON keeps its default factor (M31): a `.env` written
        before the foley engine existed must not leave its sounds priced (and recorded)
        at nothing."""
        return {**DEFAULT_RUNPOD_GPU_SECONDS_PER_OUTPUT_SECOND, **value}

    @field_validator("allowed_emails", mode="before")
    @classmethod
    def _split_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [email.strip().lower() for email in value.split(",") if email.strip()]
        return value

    @field_validator("admin_alert_emails", mode="before")
    @classmethod
    def _split_alert_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [email.strip().lower() for email in value.split(",") if email.strip()]
        return value

    @field_validator("platform_engines_allowed_roles", mode="before")
    @classmethod
    def _split_roles(cls, value: object) -> object:
        if isinstance(value, str):
            return [role.strip().lower() for role in value.split(",") if role.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def requires_admin_totp(self) -> bool:
        """M40: ADMIN_REQUIRE_TOTP, or its default for the environment."""
        if self.admin_require_totp is None:
            return self.is_production
        return self.admin_require_totp

    @field_validator("admin_require_totp", mode="before")
    @classmethod
    def _empty_means_default(cls, value: object) -> object:
        return None if isinstance(value, str) and value.strip() == "" else value

    @property
    def admin_origin(self) -> str:
        """The admin panel's origin (scheme, host, port), as browsers send it in `Origin`."""
        parts = urlsplit(self.admin_public_base_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def allowed_origins(self) -> list[str]:
        """M38: CORS_ORIGINS plus the admin origin (no `.env` change for the panel)."""
        origins = [origin.rstrip("/") for origin in self.cors_origins]
        return origins if self.admin_origin in origins else [*origins, self.admin_origin]

    @property
    def is_paddle_configured(self) -> bool:
        """M42: Paddle can be called and its webhooks checked."""
        return bool(
            self.paddle_api_key.get_secret_value()
            and self.paddle_webhook_secret.get_secret_value()
            and self.paddle_client_token
        )

    @property
    def is_runpod_configured(self) -> bool:
        """A RunPod engine can be called: the key and at least one endpoint are set."""
        return bool(self.runpod_api_key.get_secret_value()) and bool(
            self.runpod_endpoint_wan_i2v
            or self.runpod_endpoint_talking_head
            or self.runpod_endpoint_foley
        )

    @property
    def is_media_r2_configured(self) -> bool:
        """M49: the media bucket can be reached (every MEDIA_R2_* setting is set)."""
        return all(
            (
                self.media_r2_endpoint,
                self.media_r2_bucket,
                self.media_r2_access_key_id,
                self.media_r2_secret_access_key.get_secret_value(),
            )
        )

    @property
    def is_object_storage_configured(self) -> bool:
        return all(
            (
                self.object_storage_endpoint,
                self.object_storage_bucket,
                self.object_storage_access_key_id,
                self.object_storage_secret_access_key.get_secret_value(),
            )
        )

    def master_keys(self) -> MasterKeys | None:
        """The configured master keys, or None when none are set (checked at start-up)."""
        configured = self.encryption_master_keys.get_secret_value()
        if not configured:
            return None
        return MasterKeys.parse(configured, self.encryption_active_key_id)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
