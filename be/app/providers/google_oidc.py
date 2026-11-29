"""Google sign-in (OpenID Connect) with Authlib: authorization code flow with PKCE (S256),
`state`, and `nonce`; the ID token is verified (signature from Google's keys, issuer,
audience, expiry, nonce). No token is kept: only the identity it proves."""

import logging
from typing import Any

from authlib.integrations.starlette_client import OAuth, OAuthError
from starlette.requests import Request
from starlette.responses import Response

from app.config import Settings
from app.errors import ProviderPermanentError
from app.providers.base import Identity

logger = logging.getLogger(__name__)

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
SCOPES = "openid email profile"


class GoogleIdentityProvider:
    def __init__(self, *, client_id: str, client_secret: str) -> None:
        self._oauth = OAuth()
        self._oauth.register(
            "google",
            client_id=client_id,
            client_secret=client_secret,
            server_metadata_url=GOOGLE_DISCOVERY_URL,
            client_kwargs={"scope": SCOPES, "code_challenge_method": "S256"},
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "GoogleIdentityProvider":
        return cls(
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret.get_secret_value(),
        )

    @property
    def _client(self) -> Any:
        return self._oauth.create_client("google")

    async def authorization_redirect(self, request: Request, redirect_uri: str) -> Response:
        response: Response = await self._client.authorize_redirect(request, redirect_uri)
        return response

    async def identity_from_callback(self, request: Request) -> Identity:
        try:
            token = await self._client.authorize_access_token(request)
        except OAuthError as error:
            logger.info("Google sign-in failed: %s", error.error)
            raise ProviderPermanentError(
                "Google sign-in failed.", {"provider": "google", "error": error.error}
            ) from error
        claims = token.get("userinfo") or {}
        email = claims.get("email")
        if not claims.get("sub") or not isinstance(email, str):
            raise ProviderPermanentError(
                "Google did not say who signed in.", {"provider": "google"}
            )
        return Identity(
            subject=str(claims["sub"]),
            email=email,
            is_email_verified=bool(claims.get("email_verified")),
            name=str(claims.get("name") or ""),
            picture_url=claims.get("picture"),
        )


class UnavailableIdentityProvider:
    """Google sign-in is not configured (no client id): every sign-in fails with why."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def authorization_redirect(self, request: Request, redirect_uri: str) -> Response:
        raise ProviderPermanentError(self.reason, {"provider": "google"})

    async def identity_from_callback(self, request: Request) -> Identity:
        raise ProviderPermanentError(self.reason, {"provider": "google"})
