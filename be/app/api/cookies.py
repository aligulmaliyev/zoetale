"""The sign-in cookies: the session token (HttpOnly) and its CSRF token (readable by the
page, which echoes it in `X-CSRF-Token`). In production they are `Secure` and use the
`__Host-` prefix (no Domain, path `/`, HTTPS only).

M38: the admin panel has cookies of its own (`admin_session`, `admin_csrf`). Cookies ignore
ports, so on `localhost` the app (:3000) and the panel (:3001) would otherwise share one;
distinct names, and the session row's scope, keep the two sign-ins apart everywhere.
"""

from datetime import datetime
from urllib.parse import quote

from fastapi import Response

from app.config import Settings
from app.db.enums import SessionScope

_NAMES = {
    SessionScope.app: ("session", "csrf"),
    SessionScope.admin: ("admin_session", "admin_csrf"),
}


def _name(settings: Settings, name: str) -> str:
    return f"__Host-{name}" if settings.is_production else name


def session_cookie_name(settings: Settings, scope: SessionScope = SessionScope.app) -> str:
    return _name(settings, _NAMES[scope][0])


def csrf_cookie_name(settings: Settings, scope: SessionScope = SessionScope.app) -> str:
    return _name(settings, _NAMES[scope][1])


def set_session_cookies(
    response: Response,
    settings: Settings,
    *,
    token: str,
    csrf_token: str,
    expires_at: datetime,
    scope: SessionScope = SessionScope.app,
) -> None:
    response.set_cookie(
        session_cookie_name(settings, scope),
        token,
        expires=expires_at,
        path="/",
        secure=settings.is_production,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        csrf_cookie_name(settings, scope),
        csrf_token,
        expires=expires_at,
        path="/",
        secure=settings.is_production,
        httponly=False,
        samesite="strict",
    )


def clear_session_cookies(
    response: Response, settings: Settings, scope: SessionScope = SessionScope.app
) -> None:
    for name in (session_cookie_name(settings, scope), csrf_cookie_name(settings, scope)):
        response.delete_cookie(name, path="/", secure=settings.is_production)


# M40: the studio's sign-in card shows "Last used" with the method and email of this
# browser's last successful sign-in. Readable by the page (not HttpOnly), a year long; "Sign
# out" keeps it, "Sign out of all devices" clears it. It holds no secret.
LAST_SIGN_IN_COOKIE = "last_sign_in"
LAST_SIGN_IN_MAX_AGE_SECONDS = 365 * 24 * 60 * 60


def last_sign_in_cookie_name(settings: Settings) -> str:
    return _name(settings, LAST_SIGN_IN_COOKIE)


def set_last_sign_in_cookie(
    response: Response, settings: Settings, *, method: str, email: str | None
) -> None:
    response.set_cookie(
        last_sign_in_cookie_name(settings),
        quote(f"{method}:{email or ''}", safe=""),
        max_age=LAST_SIGN_IN_MAX_AGE_SECONDS,
        path="/",
        secure=settings.is_production,
        httponly=False,
        samesite="lax",
    )


def clear_last_sign_in_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        last_sign_in_cookie_name(settings), path="/", secure=settings.is_production
    )


# M43: an invite code, from `/auth/google/login?invite=` to the callback (10 minutes).
INVITE_COOKIE = "invite_code"
INVITE_MAX_AGE_SECONDS = 600


def set_invite_cookie(response: Response, settings: Settings, code: str) -> None:
    response.set_cookie(
        INVITE_COOKIE,
        code[:64],
        max_age=INVITE_MAX_AGE_SECONDS,
        path="/api/v1/auth",
        secure=settings.is_production,
        httponly=True,
        samesite="lax",
    )


def clear_invite_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(INVITE_COOKIE, path="/api/v1/auth", secure=settings.is_production)


# M46: where the studio sends the browser after a Google sign-in (`/auth/google/login?next=`),
# kept for the callback (10 minutes).
SIGN_IN_NEXT_COOKIE = "sign_in_next"


def set_sign_in_next_cookie(response: Response, settings: Settings, next_path: str) -> None:
    response.set_cookie(
        SIGN_IN_NEXT_COOKIE,
        next_path,
        max_age=INVITE_MAX_AGE_SECONDS,
        path="/api/v1/auth",
        secure=settings.is_production,
        httponly=True,
        samesite="lax",
    )


def clear_sign_in_next_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(SIGN_IN_NEXT_COOKIE, path="/api/v1/auth", secure=settings.is_production)
