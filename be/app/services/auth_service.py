"""Sign-in and sessions (CLAUDE.md §5 "Accounts and ownership").

A session is a random token in an HttpOnly cookie; the database keeps only its SHA-256
hash (and the hash of the session's CSRF token), so a database leak reveals no usable
session. A session ends after `SESSION_MAX_AGE_DAYS`, or `SESSION_IDLE_DAYS` without use.
Only allowlisted emails may sign in (`ALLOWED_EMAILS`, M38: or an access grant an admin
added) until paid registration exists; an empty allowlist lets nobody in, unless
`ALLOW_ALL_EMAILS` is set explicitly (development only).

M38: a session belongs to the app or the admin panel (`scope`). An admin session is made
only for an existing, active admin, lasts at most `ADMIN_SESSION_MAX_AGE_HOURS`, and ends
after `ADMIN_SESSION_IDLE_MINUTES` without use; anyone else is refused before a session
exists (`no_access`).
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import FIRST_ADMIN_ID
from app.db.enums import AcknowledgementKind, FeatureKey, SessionScope, UserRole, UserStatus
from app.db.models.access_grant import AccessGrant
from app.db.models.platform import InviteCode, SignInEvent
from app.db.models.user import User, UserAcknowledgement, UserSession
from app.errors import ForbiddenError, RateLimitedError, seconds_until
from app.providers.base import Identity
from app.services import email_service, platform_controls
from app.services.billing_service import grant_signup_credits
from app.services.sign_in_history import current_country

# The version of the "18 or older" confirmation text; a new text asks again.
AGE_CONFIRMATION_VERSION = "1"
# `last_seen_at` is written at most this often (not on every request).
TOUCH_INTERVAL = timedelta(minutes=5)
_TOKEN_BYTES = 32
# M47: the window of the sign-up limit per client network.
SIGNUP_WINDOW = timedelta(hours=1)
_USER_AGENT_MAX_CHARS = 300


@dataclass(frozen=True)
class SessionLimits:
    """SESSION_MAX_AGE_DAYS and SESSION_IDLE_DAYS; M38 the admin panel's
    ADMIN_SESSION_MAX_AGE_HOURS and ADMIN_SESSION_IDLE_MINUTES (`for_admin`)."""

    max_age_days: int = 30
    idle_days: int = 7
    max_age: timedelta | None = None
    idle: timedelta | None = None

    @classmethod
    def for_admin(cls, *, max_age_hours: int, idle_minutes: int) -> "SessionLimits":
        return cls(max_age=timedelta(hours=max_age_hours), idle=timedelta(minutes=idle_minutes))

    @property
    def max_age_delta(self) -> timedelta:
        return self.max_age if self.max_age is not None else timedelta(days=self.max_age_days)

    @property
    def idle_delta(self) -> timedelta:
        return self.idle if self.idle is not None else timedelta(days=self.idle_days)

    @property
    def touch_interval(self) -> timedelta:
        """`last_seen_at` is written at most this often: a twelfth of the idle limit, at
        most `TOUCH_INTERVAL` (an admin session's hour of idle is exact to five minutes)."""
        return min(TOUCH_INTERVAL, self.idle_delta / 12)


@dataclass(frozen=True)
class NewSession:
    """What the browser gets: the tokens (only here in clear) and when they expire."""

    token: str
    csrf_token: str
    expires_at: datetime
    user: User


def _now() -> datetime:
    return datetime.now(UTC)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def is_email_allowed(email: str, allowed_emails: list[str], *, allow_all: bool = False) -> bool:
    """On the allowlist, or every email when `allow_all` was set explicitly. An empty
    allowlist allows nobody."""
    if allow_all:
        return True
    return normalize_email(email) in {normalize_email(item) for item in allowed_emails}


async def may_sign_in(
    session: AsyncSession, email: str, allowed_emails: list[str], *, allow_all: bool = False
) -> bool:
    """M38: on the allowlist (the bootstrap fallback) or granted access by an admin."""
    if is_email_allowed(email, allowed_emails, allow_all=allow_all):
        return True
    granted = await session.scalar(
        select(AccessGrant.id).where(AccessGrant.email == normalize_email(email))
    )
    return granted is not None


async def sign_in(
    session: AsyncSession,
    identity: Identity,
    *,
    allowed_emails: list[str],
    limits: SessionLimits,
    allow_all_emails: bool = False,
    user_agent: str = "",
    initial_admin_email: str = "",
    scope: SessionScope = SessionScope.app,
    method: str = "google",
    invite_code: str | None = None,
    signup_ip_hash: str | None = None,
    max_signups_per_hour: int | None = None,
) -> NewSession:
    """A verified, allowlisted identity gets a user (created at the first sign-in, or the
    one it claims) and a new session; commits. The first sign-in with `initial_admin_email`
    (always allowed) claims the first admin, who owns everything made before accounts. 403
    for an unverified email, an email outside the allowlist, a disabled user, or a Google
    account other than the one the user signed in with before. M47: a new account is 429
    `rate_limited` past `max_signups_per_hour` new accounts from the same client network
    (`signup_ip_hash`, a keyed hash) in the last hour; existing users are never counted."""
    if scope is SessionScope.admin:
        return await _sign_in_admin(
            session, identity, limits=limits, user_agent=user_agent, method=method
        )
    email = normalize_email(identity.email)
    is_initial_admin = bool(initial_admin_email) and email == normalize_email(initial_admin_email)
    if not identity.is_email_verified:
        raise ForbiddenError("Your Google email address is not verified.", {"reason": "unverified"})
    invite: InviteCode | None = None
    # M43: an admin may open sign-ups to every verified Google account (`open_signups`).
    is_open = await _are_signups_open(session)
    if not is_initial_admin and not await may_sign_in(
        session, email, allowed_emails, allow_all=allow_all_emails or is_open
    ):
        if not invite_code:
            raise ForbiddenError(
                "This email address is not on the list of people who may sign in.",
                {"reason": "not_allowed"},
            )
        # M43: a valid invite code lets the email in once.
        invite = await _usable_invite(session, invite_code)
        if invite is None:
            raise ForbiddenError(
                "This invite code is not valid any more.", {"reason": "invite_invalid"}
            )
    user = await _user_for(session, identity.subject, email)
    if user is None and is_initial_admin:
        user = await _unclaimed_first_admin(session)
    if user is None:
        if signup_ip_hash is not None and max_signups_per_hour is not None:
            await _check_signup_limit(session, signup_ip_hash, max_signups_per_hour)
        user = User(
            email=email,
            role=UserRole.user,
            status=UserStatus.active,
            acknowledgements=[],
            signup_ip_hash=signup_ip_hash,
        )
        session.add(user)
        await session.flush()
        # M42: the Free plan's one-time credits.
        await grant_signup_credits(session, user.id)
        # M50: the welcome email (sent by the email worker, once).
        await email_service.queue_welcome(session, user)
    if user.status is UserStatus.disabled:
        raise ForbiddenError("This account is disabled.", {"reason": "disabled"})
    if user.status is UserStatus.deleting:
        raise ForbiddenError("This account is being deleted.", {"reason": "deleting"})
    if identity.subject is not None:
        if user.google_sub is not None and user.google_sub != identity.subject:
            raise ForbiddenError(
                "This email belongs to another Google account.", {"reason": "other_account"}
            )
        user.google_sub = identity.subject
    user.email = email
    user.display_name = identity.name or user.display_name or email.split("@", 1)[0]
    user.avatar_url = identity.picture_url or user.avatar_url
    user.last_login_at = _now()
    await session.flush()
    if invite is not None:
        invite.used_by = user.id
        invite.used_email = email
        invite.used_at = _now()
        session.add(AccessGrant(email=email, note=f"invite {invite.code}"))
    new_session = start_session(session, user, limits, user_agent, method=method)
    await session.commit()
    return new_session


async def _check_signup_limit(session: AsyncSession, ip_hash: str, max_per_hour: int) -> None:
    """429 when the network already made `max_per_hour` accounts in the last hour. A lock
    per network (held to the commit) counts parallel sign-ups one after the other."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 47))"),
        {"key": f"sign-up:{ip_hash}"},
    )
    now = _now()
    since = now - SIGNUP_WINDOW
    recent, oldest = (
        await session.execute(
            select(func.count(), func.min(User.created_at)).where(
                User.signup_ip_hash == ip_hash, User.created_at >= since
            )
        )
    ).one()
    if (recent or 0) >= max_per_hour:
        raise RateLimitedError(
            "Too many new accounts were made from this network in the last hour. Try again later.",
            {"reason": "rate_limited"},
            retry_after_seconds=seconds_until(oldest + SIGNUP_WINDOW, now) if oldest else None,
        )


async def _are_signups_open(session: AsyncSession) -> bool:
    return await platform_controls.is_enabled(session, FeatureKey.open_signups, None)


def normalize_invite_code(code: str) -> str:
    return code.strip().upper()


async def _usable_invite(session: AsyncSession, code: str) -> InviteCode | None:
    """The invite (locked) when it exists, is unused, and has not expired."""
    invite = await session.scalar(
        select(InviteCode).where(InviteCode.code == normalize_invite_code(code)).with_for_update()
    )
    if invite is None or invite.used_at is not None:
        return None
    if invite.expires_at is not None and invite.expires_at <= _now():
        return None
    return invite


NO_ACCESS = "no_access"


async def _sign_in_admin(
    session: AsyncSession,
    identity: Identity,
    *,
    limits: SessionLimits,
    user_agent: str,
    method: str,
) -> NewSession:
    """M38: an admin session for an existing, active admin with this verified Google
    account (or, with dev sign-in, email). Anyone else gets the one generic refusal, and
    nothing is created or changed."""
    email = normalize_email(identity.email)
    user = await _user_for(session, identity.subject, email) if identity.is_email_verified else None
    is_same_account = user is not None and (
        identity.subject is None or user.google_sub == identity.subject
    )
    if (
        user is None
        or not is_same_account
        or user.role is not UserRole.admin
        or user.status is not UserStatus.active
        or user.email != email
    ):
        raise ForbiddenError("No access.", {"reason": NO_ACCESS})
    user.last_login_at = _now()
    new_session = start_session(
        session, user, limits, user_agent, scope=SessionScope.admin, method=method
    )
    await session.commit()
    return new_session


async def _user_for(session: AsyncSession, subject: str | None, email: str) -> User | None:
    """The user with this Google id, else the one with this email (a user created before
    their first Google sign-in, e.g. the first admin)."""
    if subject is not None:
        by_subject = await session.scalar(select(User).where(User.google_sub == subject))
        if by_subject is not None:
            return by_subject
    return await session.scalar(select(User).where(User.email == email))


async def _unclaimed_first_admin(session: AsyncSession) -> User | None:
    """The first admin while nobody has claimed it yet."""
    admin = await session.get(User, FIRST_ADMIN_ID)
    if admin is None or admin.google_sub is not None or admin.email is not None:
        return None
    return admin


def start_session(
    session: AsyncSession,
    user: User,
    limits: SessionLimits,
    user_agent: str,
    *,
    scope: SessionScope = SessionScope.app,
    method: str = "google",
) -> NewSession:
    """A new session, and (M43) a row of the user's sign-in history."""
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    csrf_token = secrets.token_urlsafe(_TOKEN_BYTES)
    now = _now()
    expires_at = now + limits.max_age_delta
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token_hash=hash_token(csrf_token),
            expires_at=expires_at,
            last_seen_at=now,
            user_agent=user_agent[:_USER_AGENT_MAX_CHARS],
            scope=scope,
        )
    )
    session.add(
        SignInEvent(
            user_id=user.id,
            scope=scope,
            method=method,
            user_agent=user_agent[:_USER_AGENT_MAX_CHARS],
            country=current_country(),
        )
    )
    return NewSession(token=token, csrf_token=csrf_token, expires_at=expires_at, user=user)


async def resolve_session(
    session: AsyncSession,
    token: str | None,
    *,
    limits: SessionLimits,
    scope: SessionScope = SessionScope.app,
) -> UserSession | None:
    """The live session of a cookie token, or None (unknown, of the other scope, expired,
    idle, or its user disabled; M38: an admin session whose user is no longer an admin).
    An expired or idle session is deleted. Touches `last_seen_at` now and then; the
    caller's transaction commits it."""
    if not token:
        return None
    user_session = await session.scalar(
        select(UserSession).where(UserSession.token_hash == hash_token(token))
    )
    if user_session is None or user_session.scope is not scope:
        return None
    now = _now()
    is_idle = user_session.last_seen_at + limits.idle_delta < now
    if user_session.expires_at <= now or is_idle:
        await session.delete(user_session)
        await session.commit()
        return None
    if user_session.user.status is not UserStatus.active:
        return None
    if scope is SessionScope.admin and user_session.user.role is not UserRole.admin:
        return None
    if now - user_session.last_seen_at > limits.touch_interval:
        user_session.last_seen_at = now
        await session.commit()
    return user_session


def is_csrf_valid(user_session: UserSession, csrf_token: str | None) -> bool:
    """The request's CSRF token (header) is the one bound to its session."""
    if not csrf_token:
        return False
    return hmac.compare_digest(user_session.csrf_token_hash, hash_token(csrf_token))


async def sign_out(session: AsyncSession, token: str | None) -> None:
    if token:
        await session.execute(
            delete(UserSession).where(UserSession.token_hash == hash_token(token))
        )
        await session.commit()


async def sign_out_everywhere(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Delete every session of the user ("Sign out of all devices"); returns how many."""
    result = await session.execute(delete(UserSession).where(UserSession.user_id == user_id))
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def is_age_confirmed(user: User) -> bool:
    return user.has_acknowledged(AcknowledgementKind.age_18_plus, AGE_CONFIRMATION_VERSION)


async def confirm_age(session: AsyncSession, user: User) -> User:
    """Record that the user is 18 or older (Gemini API terms); commits. Idempotent."""
    if not is_age_confirmed(user):
        user.acknowledgements.append(
            UserAcknowledgement(
                kind=AcknowledgementKind.age_18_plus,
                version=AGE_CONFIRMATION_VERSION,
                acknowledged_at=_now(),
            )
        )
        await session.commit()
    return user
