from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.cookies import session_cookie_name
from app.config import Settings
from app.db.enums import FeatureKey, SessionScope
from app.db.models.user import User, UserSession
from app.db.session import get_session
from app.errors import ForbiddenError, NotFoundError, NotSignedInError, TotpRequiredError
from app.providers.base import IdentityProvider, KeyValidator, VoiceDesigner
from app.providers.factory import server_key
from app.providers.object_storage import S3ObjectStorage
from app.security.envelope import MasterKeys
from app.services import admin_auth_service, auth_service, platform_controls, storage_usage
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.auth_service import SessionLimits
from app.services.disk_usage import DiskLevel, disk_monitor
from app.services.entitlements import DefaultLimits, entitlements
from app.services.generation_access import GenerationAccess, current_access, granting
from app.services.ownership import acting_as
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.storage.r2 import create_storage

CSRF_HEADER = "x-csrf-token"
VoiceDesignerFactory = Callable[[SecretStr], VoiceDesigner]
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_storage(settings: Annotated[Settings, Depends(get_app_settings)]) -> LocalStorage:
    # M49: local disk or R2 (`MEDIA_STORAGE`).
    return create_storage(settings)


def get_generation_access(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GenerationAccess:
    """What the signed-in user may generate (set by `require_member`); outside it, only
    the server's development key counts."""
    return current_access() or GenerationAccess.from_settings(
        settings, has_key=bool(server_key(settings).get_secret_value())
    )


def get_tts_providers(
    settings: Annotated[Settings, Depends(get_app_settings)],
    access: Annotated[GenerationAccess, Depends(get_generation_access)],
) -> TtsProviders:
    """Voice lists and checks for the request, and whether the user can generate audio."""
    return TtsProviders.for_requests(settings, access)


def get_object_storage(request: Request) -> S3ObjectStorage | None:
    """M43: the platform's object storage for the admin health page (None when not set
    up); tests override it, so no test ever reaches R2."""
    storage: S3ObjectStorage | None = getattr(request.app.state, "object_storage", None)
    return storage


ObjectStorageDep = Annotated[S3ObjectStorage | None, Depends(get_object_storage)]


def get_video_providers(request: Request) -> VideoProviders:
    """Every video provider, without a key: requests plan and estimate clips but never
    start one."""
    video_providers: VideoProviders = request.app.state.video_providers
    return video_providers


def get_cost_estimator(settings: Annotated[Settings, Depends(get_app_settings)]) -> CostEstimator:
    """Estimates of paid work from the configured providers and pricing tables."""
    return CostEstimator.from_settings(settings)


def get_clip_context(
    settings: Annotated[Settings, Depends(get_app_settings)],
    video_providers: Annotated[VideoProviders, Depends(get_video_providers)],
    estimator: Annotated[CostEstimator, Depends(get_cost_estimator)],
) -> ClipContext:
    return ClipContext(
        video_providers=video_providers,
        estimator=estimator,
        animation=AnimationSettings.from_settings(settings),
        gaps=DialogueGaps(
            same_speaker_ms=settings.dialogue_line_gap_ms,
            speaker_change_ms=settings.dialogue_speaker_change_gap_ms,
        ),
    )


def get_voice_design_unavailable_reason(
    access: Annotated[GenerationAccess, Depends(get_generation_access)],
) -> str | None:
    """Why Voice Design cannot be used (None when it can); overridden in tests."""
    return access.unavailable_reason("voice_design")


def get_music_unavailable_reason(
    access: Annotated[GenerationAccess, Depends(get_generation_access)],
) -> str | None:
    """Why music cannot be generated (None when it can); overridden in tests."""
    return access.unavailable_reason("music")


def get_key_validator(request: Request) -> KeyValidator:
    validator: KeyValidator = request.app.state.key_validator
    return validator


def get_voice_designer_factory(request: Request) -> VoiceDesignerFactory:
    """Builds a Voice Design provider for a key (looking up designed voices when a user's
    key changes); replaced in tests."""
    factory: VoiceDesignerFactory = request.app.state.voice_designer_factory
    return factory


def get_master_keys(settings: Annotated[Settings, Depends(get_app_settings)]) -> MasterKeys | None:
    """The configured master keys (validated at start-up), or None."""
    return settings.master_keys()


def get_identity_provider(request: Request) -> IdentityProvider:
    provider: IdentityProvider = request.app.state.identity_provider
    return provider


def get_session_limits(settings: Annotated[Settings, Depends(get_app_settings)]) -> SessionLimits:
    return SessionLimits(
        max_age_days=settings.session_max_age_days, idle_days=settings.session_idle_days
    )


def get_admin_session_limits(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SessionLimits:
    """M38: ADMIN_SESSION_MAX_AGE_HOURS and ADMIN_SESSION_IDLE_MINUTES."""
    return SessionLimits.for_admin(
        max_age_hours=settings.admin_session_max_age_hours,
        idle_minutes=settings.admin_session_idle_minutes,
    )


async def get_current_session(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    limits: Annotated[SessionLimits, Depends(get_session_limits)],
) -> UserSession | None:
    """The request's live sign-in session (from its cookie), or None."""
    return await auth_service.resolve_session(
        session, request.cookies.get(session_cookie_name(settings)), limits=limits
    )


async def get_current_user(
    user_session: Annotated[UserSession | None, Depends(get_current_session)],
) -> User:
    """The signed-in user; 401 without a live session."""
    if user_session is None:
        raise NotSignedInError("Sign in to continue.")
    return user_session.user


def check_origin(
    request: Request, settings: Settings, scope: SessionScope = SessionScope.app
) -> None:
    """A state-changing request must come from the app's own pages (M38: an admin request
    from the admin panel's origin only); 403 otherwise. A request without `Origin` (not a
    browser form or fetch) is let through: the CSRF token still guards it."""
    origin = request.headers.get("origin")
    if scope is SessionScope.admin:
        allowed = {settings.admin_origin}
    else:
        allowed = {
            settings.public_base_url.rstrip("/"),
            *(item.rstrip("/") for item in settings.cors_origins),
        }
    if origin is not None and origin.rstrip("/") not in allowed:
        raise ForbiddenError("This request did not come from the app.", {"reason": "origin"})


async def require_csrf(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    user_session: Annotated[UserSession | None, Depends(get_current_session)],
) -> None:
    """State-changing requests of a signed-in browser: the app's origin and the session's
    CSRF token in `X-CSRF-Token` (403 otherwise; 401 without a session)."""
    if request.method in _SAFE_METHODS:
        return
    check_origin(request, settings)
    if user_session is None:
        raise NotSignedInError("Sign in to continue.")
    if not auth_service.is_csrf_valid(user_session, request.headers.get(CSRF_HEADER)):
        raise ForbiddenError("The request's CSRF token is missing or wrong.", {"reason": "csrf"})


async def require_member(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    user_session: Annotated[UserSession | None, Depends(get_current_session)],
    storage: Annotated[LocalStorage, Depends(get_storage)],
) -> AsyncIterator[User]:
    """Every route but sign-in and health: a signed-in user who confirmed being 18 or older
    (401 / 403 otherwise); state-changing requests also need the app's origin and the
    session's CSRF token. The whole request then acts as the user: loads see only their
    rows (`ownership.acting_as`), and provider work is queued only if their key can pay
    for it (`generation_access.granting`)."""
    if user_session is None:
        raise NotSignedInError("Sign in to continue.")
    user = user_session.user
    if not auth_service.is_age_confirmed(user):
        raise ForbiddenError(
            "Confirm that you are 18 or older first.", {"reason": "age_not_confirmed"}
        )
    if request.method not in _SAFE_METHODS:
        check_origin(request, settings)
        if not auth_service.is_csrf_valid(user_session, request.headers.get(CSRF_HEADER)):
            raise ForbiddenError(
                "The request's CSRF token is missing or wrong.", {"reason": "csrf"}
            )
    # M43: maintenance makes the studio read-only (admin routes, sign-in, and webhooks
    # are not behind this dependency).
    controls = await platform_controls.controls(session)
    if request.method not in _SAFE_METHODS and controls.maintenance.is_on:
        raise platform_controls.maintenance_error(controls.maintenance)
    # M42: the platform's key pays for everyone's work.
    has_key = bool(server_key(settings).get_secret_value())
    access = GenerationAccess.from_settings(settings, has_key=has_key, role=user.role)
    # M43: the features off for this user and the engines off for everyone.
    disabled = await platform_controls.disabled_features(session, user)
    access = replace(
        access,
        disabled_features=disabled,
        disabled_engines=controls.disabled_engines,
        may_use_platform_engines=(
            access.may_use_platform_engines and FeatureKey.platform_engines not in disabled
        ),
    )
    defaults = DefaultLimits.from_settings(settings)
    if request.method in _SAFE_METHODS:
        access = replace(
            access,
            storage_limit_bytes=(await entitlements(session, user, defaults)).storage_quota_bytes,
        )
    else:
        # M38 (M23): work that writes files, and uploads, are refused over the quota.
        state = await storage_usage.storage_state(session, storage, user, defaults)
        access = replace(
            access,
            storage_used_bytes=state.used_bytes,
            storage_limit_bytes=state.limit_bytes,
            # M49 (A): a critically full disk pauses work that writes files.
            is_disk_full=disk_monitor.level(
                settings.storage_root,
                warn_percent=settings.disk_warn_percent,
                critical_percent=settings.disk_critical_percent,
            )
            is DiskLevel.critical,
        )
    with acting_as(user.id), granting(access):
        yield user


async def get_admin_session(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    limits: Annotated[SessionLimits, Depends(get_admin_session_limits)],
) -> UserSession | None:
    """M38: the request's live admin-panel session (its own cookie and scope), or None."""
    return await auth_service.resolve_session(
        session,
        request.cookies.get(session_cookie_name(settings, SessionScope.admin)),
        limits=limits,
        scope=SessionScope.admin,
    )


async def require_admin(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    admin_session: Annotated[UserSession | None, Depends(get_admin_session)],
) -> User:
    """M38: every `/admin/*` route. A live admin session of an active admin, or 404 (the
    route does not exist for anyone else, an app session included). State-changing
    requests also need the admin origin and the admin session's CSRF token (403).

    M40: with ADMIN_REQUIRE_TOTP, an admin who has not turned on an authenticator code gets
    403 `totp_required` here (only the Security page, under `/auth/admin/*`, works); checked
    on every request, so turning it on unlocks the same session."""
    if admin_session is None:
        raise NotFoundError("Not found.")
    if admin_auth_service.must_set_up_totp(
        admin_session.user, requires_totp=settings.requires_admin_totp
    ):
        raise TotpRequiredError(
            "Turn on an authenticator code on the Security page first.",
            {"reason": "totp_required"},
        )
    if request.method not in _SAFE_METHODS:
        check_origin(request, settings, SessionScope.admin)
        if not auth_service.is_csrf_valid(admin_session, request.headers.get(CSRF_HEADER)):
            raise ForbiddenError(
                "The request's CSRF token is missing or wrong.", {"reason": "csrf"}
            )
    return admin_session.user


async def require_admin_session(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    admin_session: Annotated[UserSession | None, Depends(get_admin_session)],
) -> UserSession:
    """M40: the admin's own Security endpoints (`/auth/admin/*`): a live admin session (401),
    and for a change the admin origin and the admin CSRF token (403). Open while
    ADMIN_REQUIRE_TOTP still asks for an authenticator code."""
    if admin_session is None:
        raise NotSignedInError("Sign in to continue.")
    if request.method not in _SAFE_METHODS:
        check_origin(request, settings, SessionScope.admin)
        if not auth_service.is_csrf_valid(admin_session, request.headers.get(CSRF_HEADER)):
            raise ForbiddenError(
                "The request's CSRF token is missing or wrong.", {"reason": "csrf"}
            )
    return admin_session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
StorageDep = Annotated[LocalStorage, Depends(get_storage)]
TtsProvidersDep = Annotated[TtsProviders, Depends(get_tts_providers)]
VoiceDesignUnavailableDep = Annotated[str | None, Depends(get_voice_design_unavailable_reason)]
EstimatorDep = Annotated[CostEstimator, Depends(get_cost_estimator)]
ClipContextDep = Annotated[ClipContext, Depends(get_clip_context)]
GenerationAccessDep = Annotated[GenerationAccess, Depends(get_generation_access)]
MusicUnavailableDep = Annotated[str | None, Depends(get_music_unavailable_reason)]
IdentityProviderDep = Annotated[IdentityProvider, Depends(get_identity_provider)]
KeyValidatorDep = Annotated[KeyValidator, Depends(get_key_validator)]
VoiceDesignerFactoryDep = Annotated[VoiceDesignerFactory, Depends(get_voice_designer_factory)]
MasterKeysDep = Annotated[MasterKeys | None, Depends(get_master_keys)]
SessionLimitsDep = Annotated[SessionLimits, Depends(get_session_limits)]
CurrentSessionDep = Annotated[UserSession | None, Depends(get_current_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
CsrfDep = Depends(require_csrf)
MemberDep = Annotated[User, Depends(require_member)]
AdminSessionLimitsDep = Annotated[SessionLimits, Depends(get_admin_session_limits)]
AdminSessionDep = Annotated[UserSession | None, Depends(get_admin_session)]
AdminDep = Annotated[User, Depends(require_admin)]
AdminSecuritySessionDep = Annotated[UserSession, Depends(require_admin_session)]
