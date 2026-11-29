import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api.deps import require_admin, require_member
from app.api.request_id import RequestIdMiddleware
from app.api.routes import (
    account,
    admin,
    admin_business,
    admin_operations,
    assets,
    auth,
    billing,
    characters,
    clips,
    deletions,
    dev,
    email,
    exports,
    gifts,
    health,
    jobs,
    library,
    lines,
    locations,
    music,
    notifications,
    platform,
    projects,
    public,
    publish,
    review,
    scenes,
    series,
    shorts,
    tts_providers,
    voice_design,
    voice_replacements,
    voices,
)
from app.config import Settings, get_settings
from app.db.session import get_engine, get_sessionmaker
from app.errors import ConfigurationError, register_exception_handlers
from app.logging_config import configure_logging
from app.providers.factory import (
    create_billing_provider,
    create_email_dispatcher,
    create_identity_provider,
    create_key_validator,
    create_object_storage,
    create_runpod_balance_reader,
    create_voice_designer,
)
from app.providers.object_storage import S3ObjectStorage
from app.security.envelope import EnvelopeError, MasterKeys
from app.security.redaction import register_secret
from app.services import credits
from app.services.api_key_service import voice_designer_lookup
from app.services.video_providers import VideoProviders
from app.workers.billing_sweeper import BillingSweeper
from app.workers.email_worker import EmailWorker
from app.workers.export_sweeper import ExportSweeper
from app.workers.handlers import JobContext
from app.workers.runner import JobRunner
from app.workers.storage_sweeper import StorageSweeper
from app.workers.voice_sweeper import VoiceSweeper

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
OAUTH_STATE_MAX_AGE_SECONDS = 600


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run the background job runner for as long as the app is up."""
    settings: Settings = app.state.settings
    context = JobContext.from_settings(settings)
    runner = JobRunner(
        get_sessionmaker(),
        context,
        concurrency=settings.job_concurrency,
        poll_interval_seconds=settings.job_poll_interval_seconds,
        max_attempts=settings.job_max_attempts,
        user_job_concurrency=settings.user_job_concurrency,
        provider_caps={
            "gemini": settings.gemini_global_concurrency,
            "elevenlabs": settings.elevenlabs_global_concurrency,
            "runpod": settings.runpod_global_concurrency,
        },
    )
    sweeper = VoiceSweeper(
        get_sessionmaker(),
        voice_designer_lookup(settings, settings.master_keys()),
        interval_seconds=settings.voice_deletion_interval_seconds,
        max_attempts=settings.voice_deletion_max_attempts,
        candidate_max_age_days=settings.voice_candidate_max_age_days,
    )
    export_sweeper = ExportSweeper(
        context.storage,
        max_age_hours=settings.export_max_age_hours,
        sessionmaker=get_sessionmaker(),
    )
    storage_sweeper = StorageSweeper(
        get_sessionmaker(),
        context.storage,
        disk_warn_percent=settings.disk_warn_percent,
        disk_critical_percent=settings.disk_critical_percent,
    )
    billing_sweeper = BillingSweeper(get_sessionmaker(), grace_days=settings.billing_grace_days)
    # M50: the email queue (and, with EMAIL_ENABLED, the team's summary and alerts).
    email_worker = EmailWorker(
        get_sessionmaker(),
        create_email_dispatcher(settings),
        settings,
        balance_reader=create_runpod_balance_reader(settings),
    )
    # M48: which release is running (APP_VERSION from the image), in the first log line.
    logger.info("Zoetale API %s starting", settings.app_version)
    await runner.start()
    sweeper.start()
    export_sweeper.start()
    storage_sweeper.start()
    billing_sweeper.start()
    email_worker.start()
    app.state.job_runner = runner
    app.state.is_shutting_down = False
    try:
        yield
    finally:
        # M41: new requests get 503 `unavailable` (with Retry-After) from here on.
        app.state.is_shutting_down = True
        await email_worker.stop()
        await billing_sweeper.stop()
        await storage_sweeper.stop()
        await export_sweeper.stop()
        await sweeper.stop()
        await runner.stop()
        await get_engine().dispose()


def check_settings(settings: Settings) -> None:
    """Refuse to start with unsafe settings (raises `ConfigurationError`)."""
    configured_master_keys = settings.encryption_master_keys.get_secret_value()
    if configured_master_keys or settings.encryption_active_key_id:
        try:
            MasterKeys.parse(configured_master_keys, settings.encryption_active_key_id)
        except EnvelopeError as error:
            raise ConfigurationError(str(error)) from None
    if settings.media_storage == "r2" and not settings.is_media_r2_configured:
        raise ConfigurationError(
            "MEDIA_R2_ENDPOINT, MEDIA_R2_BUCKET, MEDIA_R2_ACCESS_KEY_ID, and "
            "MEDIA_R2_SECRET_ACCESS_KEY must be set when MEDIA_STORAGE=r2."
        )
    if (
        settings.email_enabled
        and settings.email_provider == "resend"
        and not settings.resend_api_key.get_secret_value()
    ):
        raise ConfigurationError(
            "RESEND_API_KEY must be set when EMAIL_ENABLED=true and EMAIL_PROVIDER=resend."
        )
    if not settings.is_production:
        return
    if not configured_master_keys:
        raise ConfigurationError(
            "ENCRYPTION_MASTER_KEYS and ENCRYPTION_ACTIVE_KEY_ID must be set when "
            "APP_ENV=production (admins' authenticator secrets are stored encrypted)."
        )
    if not settings.gemini_api_key.get_secret_value():
        raise ConfigurationError(
            "GEMINI_API_KEY must be set when APP_ENV=production: the platform pays for every "
            "user's Gemini work (M42)."
        )
    if settings.billing_provider == "fake":
        raise ConfigurationError(
            "BILLING_PROVIDER=fake is for development and tests; use paddle (or off, until "
            "Paddle is ready) when APP_ENV=production."
        )
    if settings.billing_provider == "paddle" and not settings.is_paddle_configured:
        raise ConfigurationError(
            "PADDLE_API_KEY, PADDLE_WEBHOOK_SECRET, and PADDLE_CLIENT_TOKEN must be set when "
            "BILLING_PROVIDER=paddle and APP_ENV=production."
        )
    if settings.dev_login_enabled:
        raise ConfigurationError("DEV_LOGIN_ENABLED must be off when APP_ENV=production.")
    if settings.allow_all_emails:
        raise ConfigurationError(
            "ALLOW_ALL_EMAILS must be off when APP_ENV=production (until paid registration)."
        )
    if not settings.session_secret.get_secret_value():
        raise ConfigurationError("SESSION_SECRET must be set when APP_ENV=production.")
    if not settings.public_base_url.startswith("https://"):
        raise ConfigurationError("PUBLIC_BASE_URL must use https when APP_ENV=production.")
    if not settings.admin_public_base_url.startswith("https://"):
        raise ConfigurationError("ADMIN_PUBLIC_BASE_URL must use https when APP_ENV=production.")
    if settings.admin_require_totp is False:
        raise ConfigurationError(
            "ADMIN_REQUIRE_TOTP must not be false when APP_ENV=production: admins sign in "
            "with a password and an authenticator code."
        )
    if settings.is_runpod_configured and not settings.is_object_storage_configured:
        raise ConfigurationError(
            "OBJECT_STORAGE_ENDPOINT, OBJECT_STORAGE_BUCKET, OBJECT_STORAGE_ACCESS_KEY_ID, and "
            "OBJECT_STORAGE_SECRET_ACCESS_KEY must be set when a RunPod engine is configured "
            "and APP_ENV=production (RunPod workers exchange media through it)."
        )


def register_platform_secrets(settings: Settings) -> None:
    """The platform's own secrets (M25: the RunPod key, the object storage secret; M28: the
    ElevenLabs key) are masked in every log line, error, and response, like users' Gemini
    keys."""
    for secret in (
        settings.runpod_api_key,
        settings.object_storage_secret_access_key,
        # M49: the media bucket's secret.
        settings.media_r2_secret_access_key,
        settings.elevenlabs_api_key,
        # M42: the platform's Gemini key and the billing secrets.
        settings.gemini_api_key,
        settings.paddle_api_key,
        settings.paddle_webhook_secret,
        # M50: Resend's key and its webhook's signing secret.
        settings.resend_api_key,
        settings.resend_webhook_secret,
    ):
        if secret.get_secret_value():
            register_secret(secret.get_secret_value())
    # M50: Resend's webhook secret is `whsec_` + the base64 signing key; the key alone too.
    webhook_key = settings.resend_webhook_secret.get_secret_value().removeprefix("whsec_")
    if webhook_key:
        register_secret(webhook_key)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    check_settings(settings)
    configure_logging(settings.log_level)
    register_platform_secrets(settings)
    credits.configure(settings.credit_cost_usd, settings.voice_design_credits)

    app = FastAPI(title="Zoetale", version="0.1.0", lifespan=_lifespan)
    app.state.settings = settings
    # Requests plan clips (estimates); jobs start them (no clip is paid with a user's key).
    app.state.video_providers = VideoProviders.from_settings(settings)
    app.state.identity_provider = create_identity_provider(settings)
    app.state.key_validator = create_key_validator(settings)
    app.state.billing_provider = create_billing_provider(settings)
    object_storage = create_object_storage(settings)
    app.state.object_storage = (
        object_storage if isinstance(object_storage, S3ObjectStorage) else None
    )
    app.state.voice_designer_factory = partial(create_voice_designer, settings)
    # Only the OAuth handshake (state, nonce, PKCE verifier) lives in this signed cookie;
    # sign-in sessions are server-side rows.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret.get_secret_value() or secrets.token_urlsafe(32),
        session_cookie="oauth_state",
        max_age=OAUTH_STATE_MAX_AGE_SECONDS,
        path=f"{API_PREFIX}/auth",
        same_site="lax",
        https_only=settings.is_production,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # M41: outermost, so every response (and every log line of a request) has its id.
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    for router in (
        health.router,
        auth.router,
        public.router,
        gifts.public_router,
        billing.webhooks_router,
        # M50: one-click unsubscribe (the link's token is the proof) and Resend's webhook.
        email.public_router,
        email.webhooks_router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    if settings.app_env == "development":
        # M41: a route that fails on purpose, so the apps' error states can be seen.
        app.include_router(dev.router, prefix=API_PREFIX)
    # Everything else needs a signed-in, confirmed user and acts as them.
    for router in (
        projects.router,
        deletions.router,
        review.router,
        series.router,
        scenes.router,
        characters.router,
        library.router,
        lines.router,
        jobs.router,
        assets.router,
        voices.router,
        voices.samples_router,
        voice_design.router,
        voice_replacements.router,
        clips.projects_router,
        clips.scenes_router,
        clips.series_router,
        clips.pricing_router,
        clips.mix_router,
        exports.series_router,
        exports.compilations_router,
        music.series_router,
        music.tracks_router,
        music.projects_router,
        locations.series_router,
        locations.router,
        shorts.projects_router,
        publish.router,
        shorts.router,
        tts_providers.router,
        account.router,
        email.router,
        billing.router,
        gifts.router,
        platform.router,
        notifications.router,
    ):
        app.include_router(router, prefix=API_PREFIX, dependencies=[Depends(require_member)])
    # M38: the admin panel's API, for admin sessions on the admin origin only (404 otherwise).
    for router in (
        admin.router,
        billing.admin_router,
        gifts.admin_router,
        admin_business.router,
        admin_operations.router,
        email.admin_router,
        notifications.admin_router,
    ):
        app.include_router(router, prefix=API_PREFIX, dependencies=[Depends(require_admin)])
    return app


app = create_app()
