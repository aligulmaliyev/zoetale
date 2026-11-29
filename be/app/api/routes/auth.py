import secrets
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.cookies import (
    INVITE_COOKIE,
    SIGN_IN_NEXT_COOKIE,
    clear_invite_cookie,
    clear_last_sign_in_cookie,
    clear_session_cookies,
    clear_sign_in_next_cookie,
    session_cookie_name,
    set_invite_cookie,
    set_last_sign_in_cookie,
    set_session_cookies,
    set_sign_in_next_cookie,
)
from app.api.deps import (
    AdminSecuritySessionDep,
    AdminSessionDep,
    AdminSessionLimitsDep,
    CsrfDep,
    CurrentUserDep,
    IdentityProviderDep,
    MasterKeysDep,
    SessionDep,
    SessionLimitsDep,
    SettingsDep,
    check_origin,
)
from app.config import Settings
from app.db.enums import FeatureKey, SessionScope
from app.db.models.user import User
from app.errors import (
    ForbiddenError,
    NotFoundError,
    NotSignedInError,
    ProviderPermanentError,
    RateLimitedError,
)
from app.providers.base import Identity
from app.providers.google_oidc import UnavailableIdentityProvider
from app.schemas.auth import (
    AdminCodeLoginRequest,
    AdminLoginRead,
    AdminLoginRequest,
    AdminMeRead,
    AdminPasswordChange,
    AdminSecurityRead,
    AuthConfigRead,
    DevLoginRequest,
    MeRead,
    TotpCode,
    TotpDisable,
    TotpSetupRead,
)
from app.security import totp
from app.services import (
    admin_auth_service,
    api_key_service,
    auth_service,
    platform_controls,
    waitlist_service,
)
from app.services.auth_service import NewSession
from app.studio_urls import after_sign_in_url, safe_next_path

router = APIRouter(prefix="/auth", tags=["auth"])

CALLBACK_PATH = "/api/v1/auth/google/callback"
# M40: signs the admin sign-in's code-step challenge and hashes client addresses when
# SESSION_SECRET is not set (development); production requires SESSION_SECRET.
_FALLBACK_SECRET = secrets.token_urlsafe(32)


def _base_url(settings: Settings) -> str:
    return settings.public_base_url.rstrip("/")


async def _admin_me(session: AsyncSession, settings: Settings, user: User) -> AdminMeRead:
    me = await _me(session, user)
    return AdminMeRead(
        **me.model_dump(),
        must_set_up_totp=admin_auth_service.must_set_up_totp(
            user, requires_totp=settings.requires_admin_totp
        ),
    )


async def _me(session: AsyncSession, user: User) -> MeRead:
    return MeRead.from_model(
        user, has_api_key=await api_key_service.has_active_key(session, user.id)
    )


def _is_dev_login_enabled(settings: Settings) -> bool:
    return settings.dev_login_enabled and not settings.is_production


def _sign_in_page(settings: Settings, error: str) -> RedirectResponse:
    query = urlencode({"error": error})
    return RedirectResponse(
        f"{_base_url(settings)}/sign-in?{query}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/config")
async def read_auth_config(
    settings: SettingsDep, identity_provider: IdentityProviderDep, session: SessionDep
) -> AuthConfigRead:
    disabled = await platform_controls.disabled_features(session, None)
    return AuthConfigRead(
        is_google_enabled=not isinstance(identity_provider, UnavailableIdentityProvider),
        is_dev_login_enabled=_is_dev_login_enabled(settings),
        is_apple_sign_in_shown=FeatureKey.apple_sign_in not in disabled,
        is_email_sign_in_shown=FeatureKey.email_sign_in not in disabled,
        is_signup_open=FeatureKey.open_signups not in disabled,
    )


@router.get("/google/login", response_class=RedirectResponse, status_code=status.HTTP_302_FOUND)
async def google_login(
    request: Request,
    settings: SettingsDep,
    identity_provider: IdentityProviderDep,
    invite: Annotated[str | None, Query(max_length=64)] = None,
    next_path: Annotated[str | None, Query(alias="next", max_length=512)] = None,
) -> Response:
    """Send the browser to Google (authorization code flow with PKCE, state, and nonce).
    M40: the studio only; the admin panel signs in with a password. M43: an invite code
    rides along in a short-lived cookie for the callback. M46: so does `next`, the page to
    land on afterwards."""
    try:
        response = await identity_provider.authorization_redirect(
            request, f"{_base_url(settings)}{CALLBACK_PATH}"
        )
    except ProviderPermanentError:
        return _sign_in_page(settings, "unavailable")
    if invite:
        set_invite_cookie(response, settings, invite)
    # M46: where to land afterwards (a path on this site only; otherwise the studio's home).
    safe_next = safe_next_path(next_path)
    if safe_next:
        set_sign_in_next_cookie(response, settings, safe_next)
    return response


@router.get(
    "/google/callback", response_class=RedirectResponse, status_code=status.HTTP_303_SEE_OTHER
)
async def google_callback(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    limits: SessionLimitsDep,
    identity_provider: IdentityProviderDep,
) -> Response:
    """Google sends the browser back here: verify, sign in, and go to the studio (or back to
    its sign-in page with why it failed). M40: a successful sign-in also remembers the
    method and email for the sign-in card's "Last used" (`last_sign_in`)."""
    try:
        identity = await identity_provider.identity_from_callback(request)
    except ProviderPermanentError:
        return _sign_in_page(settings, "google_failed")
    try:
        new_session = await auth_service.sign_in(
            session,
            identity,
            allowed_emails=settings.allowed_emails,
            allow_all_emails=settings.allow_all_emails,
            initial_admin_email=settings.initial_admin_email,
            limits=limits,
            user_agent=request.headers.get("user-agent", ""),
            invite_code=request.cookies.get(INVITE_COOKIE),
            signup_ip_hash=_signup_hash(request, settings),
            max_signups_per_hour=settings.signup_max_per_hour,
        )
    except (ForbiddenError, RateLimitedError) as error:
        reason = "rate_limited" if isinstance(error, RateLimitedError) else None
        failed = _sign_in_page(settings, reason or str(error.details.get("reason", "forbidden")))
        clear_invite_cookie(failed, settings)
        clear_sign_in_next_cookie(failed, settings)
        return failed
    # M46: the page the sign-in started from, or the studio's home (`/app`).
    response = RedirectResponse(
        after_sign_in_url(settings.public_base_url, request.cookies.get(SIGN_IN_NEXT_COOKIE)),
        status_code=status.HTTP_303_SEE_OTHER,
    )
    clear_invite_cookie(response, settings)
    clear_sign_in_next_cookie(response, settings)
    set_session_cookies(
        response,
        settings,
        token=new_session.token,
        csrf_token=new_session.csrf_token,
        expires_at=new_session.expires_at,
    )
    set_last_sign_in_cookie(response, settings, method="google", email=new_session.user.email)
    return response


@router.post("/dev-login")
async def dev_login(
    body: DevLoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: SessionLimitsDep,
) -> MeRead:
    """Development only (`APP_ENV=development` and `DEV_LOGIN_ENABLED`): sign in by email,
    allowlist still applies. 404 otherwise."""
    if not _is_dev_login_enabled(settings):
        raise NotFoundError("Not found.")
    check_origin(request, settings)
    identity = Identity(
        subject=None,
        email=body.email,
        is_email_verified=True,
        name=body.email.split("@", 1)[0],
        picture_url=None,
    )
    new_session = await auth_service.sign_in(
        session,
        identity,
        allowed_emails=settings.allowed_emails,
        allow_all_emails=settings.allow_all_emails,
        initial_admin_email=settings.initial_admin_email,
        limits=limits,
        user_agent=request.headers.get("user-agent", ""),
        method="development",
        invite_code=body.invite,
        signup_ip_hash=_signup_hash(request, settings),
        max_signups_per_hour=settings.signup_max_per_hour,
    )
    set_session_cookies(
        response,
        settings,
        token=new_session.token,
        csrf_token=new_session.csrf_token,
        expires_at=new_session.expires_at,
    )
    return await _me(session, new_session.user)


@router.get("/me")
async def read_me(user: CurrentUserDep, session: SessionDep) -> MeRead:
    """The signed-in user (401 without a session)."""
    return await _me(session, user)


@router.post("/confirm-age", dependencies=[CsrfDep])
async def confirm_age(user: CurrentUserDep, session: SessionDep) -> MeRead:
    """Record that the user is 18 or older (Gemini API terms)."""
    return await _me(session, await auth_service.confirm_age(session, user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[CsrfDep])
async def logout(
    request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> None:
    await auth_service.sign_out(session, request.cookies.get(session_cookie_name(settings)))
    clear_session_cookies(response, settings)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT, dependencies=[CsrfDep])
async def logout_everywhere(
    user: CurrentUserDep, response: Response, session: SessionDep, settings: SettingsDep
) -> None:
    """Sign out of all devices: every session of the user ends."""
    await auth_service.sign_out_everywhere(session, user.id)
    clear_session_cookies(response, settings)
    clear_last_sign_in_cookie(response, settings)


# --- M38: the admin panel's sign-in (its own cookies, origin, and session limits) ---------------


@router.post("/admin/dev-login")
async def admin_dev_login(
    body: DevLoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: AdminSessionLimitsDep,
) -> AdminMeRead:
    """Development only: an admin session by email (an existing, active admin only;
    403 `no_access` for anyone else, nothing created). 404 when dev sign-in is off."""
    if not _is_dev_login_enabled(settings):
        raise NotFoundError("Not found.")
    check_origin(request, settings, SessionScope.admin)
    identity = Identity(
        subject=None,
        email=body.email,
        is_email_verified=True,
        name=body.email.split("@", 1)[0],
        picture_url=None,
    )
    new_session = await auth_service.sign_in(
        session,
        identity,
        allowed_emails=settings.allowed_emails,
        limits=limits,
        user_agent=request.headers.get("user-agent", ""),
        scope=SessionScope.admin,
        method="development",
    )
    set_session_cookies(
        response,
        settings,
        token=new_session.token,
        csrf_token=new_session.csrf_token,
        expires_at=new_session.expires_at,
        scope=SessionScope.admin,
    )
    return await _admin_me(session, settings, new_session.user)


@router.get("/admin/me")
async def read_admin_me(
    admin_session: AdminSessionDep, session: SessionDep, settings: SettingsDep
) -> AdminMeRead:
    """The admin signed in to the panel (401 without a live admin session)."""
    if admin_session is None:
        raise NotSignedInError("Sign in to continue.")
    return await _admin_me(session, settings, admin_session.user)


@router.post("/admin/logout", status_code=status.HTTP_204_NO_CONTENT)
async def admin_logout(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    admin_session: AdminSessionDep,
) -> None:
    """End the panel's session (the app's stays)."""
    if admin_session is not None:
        check_origin(request, settings, SessionScope.admin)
        if not auth_service.is_csrf_valid(admin_session, request.headers.get("x-csrf-token")):
            raise ForbiddenError(
                "The request's CSRF token is missing or wrong.", {"reason": "csrf"}
            )
        await auth_service.sign_out(
            session, request.cookies.get(session_cookie_name(settings, SessionScope.admin))
        )
    clear_session_cookies(response, settings, SessionScope.admin)


# --- M40: the admin panel's password and authenticator code ----------------------------------


def _secret(settings: Settings) -> str:
    return settings.session_secret.get_secret_value() or _FALLBACK_SECRET


def _client_hash(request: Request, settings: Settings) -> str:
    """The client address as a keyed hash (the per-address limit); behind the deployment's
    proxy it needs uvicorn `--proxy-headers` (M24), as for the waitlist."""
    address = request.client.host if request.client else "unknown"
    return waitlist_service.hash_address(f"admin-sign-in:{address}", _secret(settings))


def _signup_hash(request: Request, settings: Settings) -> str:
    """M47: the client network a new account comes from, as a keyed hash (the sign-up limit
    per network); kept on the user, never the address."""
    address = request.client.host if request.client else "unknown"
    return waitlist_service.hash_address(f"sign-up:{address}", _secret(settings))


def _set_admin_cookies(response: Response, settings: Settings, new_session: NewSession) -> None:
    set_session_cookies(
        response,
        settings,
        token=new_session.token,
        csrf_token=new_session.csrf_token,
        expires_at=new_session.expires_at,
        scope=SessionScope.admin,
    )


@router.post("/admin/login")
async def admin_login(
    body: AdminLoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: AdminSessionLimitsDep,
) -> AdminLoginRead:
    """An admin's email and password: a session, or (TOTP on) a challenge for the code step.
    Every refusal is 401 `invalid_credentials`; 429 `rate_limited` past the address's limit."""
    check_origin(request, settings, SessionScope.admin)
    outcome = await admin_auth_service.sign_in_with_password(
        session,
        body.email,
        body.password.get_secret_value(),
        ip_hash=_client_hash(request, settings),
        challenge_key=_secret(settings).encode(),
        limits=limits,
        user_agent=request.headers.get("user-agent", ""),
    )
    if outcome.new_session is None:
        return AdminLoginRead(totp_required=True, challenge=outcome.challenge)
    _set_admin_cookies(response, settings, outcome.new_session)
    return AdminLoginRead(
        totp_required=False, me=await _admin_me(session, settings, outcome.new_session.user)
    )


@router.post("/admin/login/totp")
async def admin_login_code(
    body: AdminCodeLoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: AdminSessionLimitsDep,
    master_keys: MasterKeysDep,
) -> AdminMeRead:
    """The code step: the challenge from the password step and a 6-digit code."""
    check_origin(request, settings, SessionScope.admin)
    new_session = await admin_auth_service.sign_in_with_code(
        session,
        body.challenge,
        body.code,
        ip_hash=_client_hash(request, settings),
        challenge_key=_secret(settings).encode(),
        master_keys=master_keys,
        limits=limits,
        user_agent=request.headers.get("user-agent", ""),
    )
    _set_admin_cookies(response, settings, new_session)
    return await _admin_me(session, settings, new_session.user)


def _security(settings: Settings, user: User, master_keys: object) -> AdminSecurityRead:
    return AdminSecurityRead.from_model(
        user,
        is_totp_required=settings.requires_admin_totp,
        can_set_up_totp=master_keys is not None,
    )


@router.get("/admin/security")
async def read_admin_security(
    current: AdminSecuritySessionDep,
    settings: SettingsDep,
    master_keys: MasterKeysDep,
) -> AdminSecurityRead:
    return _security(settings, current.user, master_keys)


@router.post("/admin/password")
async def change_admin_password(
    body: AdminPasswordChange,
    current: AdminSecuritySessionDep,
    session: SessionDep,
    settings: SettingsDep,
    master_keys: MasterKeysDep,
) -> AdminSecurityRead:
    """Change the password (the current one is needed once one is set); every other admin
    session of the user ends."""
    await admin_auth_service.change_password(
        session,
        current.user,
        current_password=(
            body.current_password.get_secret_value() if body.current_password else None
        ),
        new_password=body.new_password.get_secret_value(),
        current_session_id=current.id,
    )
    return _security(settings, current.user, master_keys)


@router.post("/admin/totp/setup")
async def set_up_admin_totp(
    current: AdminSecuritySessionDep,
    session: SessionDep,
    settings: SettingsDep,
    master_keys: MasterKeysDep,
) -> TotpSetupRead:
    """A new authenticator key (in groups of 4, and as an `otpauth://` link); confirm it
    with a code to turn it on."""
    user = current.user
    setup = await admin_auth_service.set_up_totp(session, user, master_keys)
    return TotpSetupRead(
        secret=setup.secret,
        secret_groups=totp.grouped(setup.secret),
        otpauth_uri=setup.otpauth_uri,
    )


@router.post("/admin/totp/enable")
async def enable_admin_totp(
    body: TotpCode,
    current: AdminSecuritySessionDep,
    session: SessionDep,
    settings: SettingsDep,
    master_keys: MasterKeysDep,
) -> AdminSecurityRead:
    user = current.user
    await admin_auth_service.enable_totp(session, user, body.code, master_keys)
    return _security(settings, user, master_keys)


@router.post("/admin/totp/disable")
async def disable_admin_totp(
    body: TotpDisable,
    current: AdminSecuritySessionDep,
    session: SessionDep,
    settings: SettingsDep,
    master_keys: MasterKeysDep,
) -> AdminSecurityRead:
    """Turn the authenticator code off: the password and a current code."""
    user = current.user
    await admin_auth_service.disable_totp(
        session,
        user,
        password=body.password.get_secret_value(),
        code=body.code,
        master_keys=master_keys,
    )
    return _security(settings, user, master_keys)
