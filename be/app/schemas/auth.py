import uuid
from datetime import datetime

from pydantic import BaseModel, Field, SecretStr

from app.db.enums import UserRole
from app.db.models.user import User
from app.db.models.user_api_key import UserApiKey
from app.schemas.scene import InvalidationRead
from app.services.api_key_service import KeyChange, has_acknowledged_terms
from app.services.auth_service import is_age_confirmed


class MeRead(BaseModel):
    """The signed-in user."""

    id: uuid.UUID
    email: str | None
    display_name: str
    avatar_url: str | None
    role: UserRole
    is_age_confirmed: bool = Field(
        description="Confirmed being 18 or older; nothing else works until then."
    )
    has_api_key: bool = Field(description="Has saved their own Gemini key (M22).")
    has_acknowledged_gemini_terms: bool = Field(
        description="Acknowledged the current version of the Gemini terms."
    )

    @classmethod
    def from_model(cls, user: User, *, has_api_key: bool) -> "MeRead":
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            role=user.role,
            is_age_confirmed=is_age_confirmed(user),
            has_api_key=has_api_key,
            has_acknowledged_gemini_terms=has_acknowledged_terms(user),
        )


class AuthConfigRead(BaseModel):
    """How the sign-in page may sign in."""

    is_google_enabled: bool
    is_dev_login_enabled: bool
    # M43: whether the card shows the Apple and email options (still "Soon"): the feature
    # flags' global values (nobody is signed in yet).
    is_apple_sign_in_shown: bool = True
    is_email_sign_in_shown: bool = True
    # M47: whether every verified Google account may sign up (`open_signups`), so the public
    # site says "Start free" instead of "Request access".
    is_signup_open: bool = False


class DevLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    # M43: an invite code (the studio's development sign-in only).
    invite: str | None = Field(default=None, max_length=64)


class GeminiTermsRead(BaseModel):
    """The Gemini terms a user acknowledges before saving a key (Markdown)."""

    version: str
    text: str
    is_acknowledged: bool


class GeminiTermsAcknowledge(BaseModel):
    version: str = Field(min_length=1, max_length=40)


class ApiKeyRead(BaseModel):
    """The user's key as the app shows it: never the key, only its last four characters."""

    has_key: bool
    last4: str | None
    validated_at: datetime | None
    can_store_keys: bool = Field(
        description="The server has master keys configured (it can store a key)."
    )

    @classmethod
    def from_model(cls, key: UserApiKey | None, *, can_store_keys: bool) -> "ApiKeyRead":
        return cls(
            has_key=key is not None,
            last4=key.last4 if key is not None else None,
            validated_at=key.validated_at if key is not None else None,
            can_store_keys=can_store_keys,
        )


class ApiKeyChangeRead(ApiKeyRead):
    """After saving or removing a key: designed voices the key cannot reach were replaced
    (each recorded as a voice replacement), and what that made stale."""

    replaced_voice_count: int
    invalidations: list[InvalidationRead]

    @classmethod
    def from_change(cls, change: KeyChange, *, can_store_keys: bool) -> "ApiKeyChangeRead":
        base = ApiKeyRead.from_model(change.key, can_store_keys=can_store_keys)
        return cls(
            **base.model_dump(),
            replaced_voice_count=change.replaced_voices,
            invalidations=[
                InvalidationRead.from_invalidation(item) for item in change.invalidations
            ],
        )


class ApiKeyUpdate(BaseModel):
    """The key itself: accepted in this request, never returned or logged."""

    api_key: SecretStr = Field(min_length=1, max_length=500)


class AccountDelete(BaseModel):
    """Deleting the account: the user types their email to confirm."""

    confirm_email: str = Field(min_length=3, max_length=320)


# --- M40: the admin panel's sign-in --------------------------------------------------------------


class AdminMeRead(MeRead):
    """The admin signed in to the panel."""

    must_set_up_totp: bool = Field(
        description="ADMIN_REQUIRE_TOTP and no authenticator code yet: only the Security page."
    )


class AdminLoginRequest(BaseModel):
    """The password is accepted in this request only: never returned or logged."""

    email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)


class AdminLoginRead(BaseModel):
    """Signed in (`me`), or the code step comes next (`challenge`, valid 5 minutes)."""

    totp_required: bool
    challenge: str | None = None
    me: AdminMeRead | None = None


class AdminCodeLoginRequest(BaseModel):
    challenge: str = Field(min_length=1, max_length=2000)
    code: str = Field(min_length=1, max_length=20)


class AdminSecurityRead(BaseModel):
    """The admin's own sign-in settings (never a secret)."""

    has_password: bool
    password_set_at: datetime | None
    is_totp_enabled: bool
    totp_enabled_at: datetime | None
    is_totp_pending: bool = Field(description="A key is set up but not confirmed with a code.")
    is_totp_required: bool = Field(description="ADMIN_REQUIRE_TOTP is on for this server.")
    can_set_up_totp: bool = Field(description="The server can store an authenticator key.")

    @classmethod
    def from_model(
        cls, user: User, *, is_totp_required: bool, can_set_up_totp: bool
    ) -> "AdminSecurityRead":
        return cls(
            has_password=user.password_hash is not None,
            password_set_at=user.password_set_at,
            is_totp_enabled=user.totp_enabled_at is not None,
            totp_enabled_at=user.totp_enabled_at,
            is_totp_pending=user.totp_enabled_at is None
            and user.totp_secret_ciphertext is not None,
            is_totp_required=is_totp_required,
            can_set_up_totp=can_set_up_totp,
        )


class AdminPasswordChange(BaseModel):
    """`current_password` is needed once a password is set."""

    current_password: SecretStr | None = Field(default=None, max_length=1024)
    new_password: SecretStr = Field(min_length=1, max_length=1024)


class TotpSetupRead(BaseModel):
    """The new authenticator key, shown once to be added to an app, then confirmed."""

    secret: str
    secret_groups: list[str]
    otpauth_uri: str


class TotpCode(BaseModel):
    code: str = Field(min_length=1, max_length=20)


class TotpDisable(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=1024)
    code: str = Field(min_length=1, max_length=20)
