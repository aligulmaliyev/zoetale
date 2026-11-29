"""A user's own Gemini key (CLAUDE.md §5 "Gemini key"): save, show, remove, and decrypt.

- Saving needs the current Gemini terms acknowledged, configured master keys, and a key
  Google accepts (a free call, `KeyValidator`). Only then is it sealed
  (`app/security/envelope.py`) and stored; the response carries its last four characters.
- The plaintext is never stored, logged, or returned. Every key this process receives or
  decrypts is registered for redaction (`register_secret`), so even an error that quotes it
  is masked.
- Replacing or removing a key is `409` while the user has provider work queued or running
  (that work is paid with the key). The old key becomes `retiring`: kept encrypted only
  while designed voices made with it still exist on Google, then destroyed (row deleted).
"""

import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import SecretStr
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    AcknowledgementKind,
    ApiKeyStatus,
    DesignedVoiceStatus,
    VoiceReplacementReason,
)
from app.db.models.designed_voice import DesignedVoice
from app.db.models.user import User, UserAcknowledgement
from app.db.models.user_api_key import UserApiKey
from app.errors import (
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
    ProviderPermanentError,
    TermsNotAcknowledgedError,
)
from app.legal.terms import GEMINI_TERMS_VERSION
from app.providers.base import KeyValidator, VoiceDesigner
from app.providers.factory import create_voice_designer, server_key
from app.security.envelope import EnvelopeError, MasterKeys, SealedSecret, open_sealed, seal
from app.security.redaction import register_secret
from app.services.api_key_voices import move_voices_to_key, reachable_voice_ids, voices_of_key
from app.services.generation_access import has_provider_work_in_progress
from app.services.state_machine import Invalidation, set_api_key_status
from app.services.voice_service import TtsProviders

logger = logging.getLogger(__name__)

KEY_MIN_CHARS = 20
KEY_MAX_CHARS = 200
_KEY_SHAPE = re.compile(r"^[\x21-\x7e]+$")
_REJECTED_STATUS_CODES = frozenset({400, 401, 403})


@dataclass(frozen=True)
class ResolvedKey:
    """A decrypted key for one job or call; `api_key_id` is None for the server's
    development key."""

    api_key_id: uuid.UUID | None
    secret: SecretStr

    def __repr__(self) -> str:
        return f"ResolvedKey(api_key_id={self.api_key_id}, secret=**********)"


def _now() -> datetime:
    return datetime.now(UTC)


def associated_data(key_id: uuid.UUID, user_id: uuid.UUID) -> bytes:
    """Binds a ciphertext to its row and owner: copied elsewhere, it does not decrypt."""
    return f"user_api_keys:v1|{key_id}|{user_id}".encode()


def has_acknowledged_terms(user: User) -> bool:
    return user.has_acknowledged(AcknowledgementKind.gemini_terms, GEMINI_TERMS_VERSION)


async def active_key(session: AsyncSession, user_id: uuid.UUID) -> UserApiKey | None:
    return await session.scalar(
        select(UserApiKey).where(
            UserApiKey.user_id == user_id, UserApiKey.status == ApiKeyStatus.active
        )
    )


async def has_active_key(session: AsyncSession, user_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(
            exists().where(UserApiKey.user_id == user_id, UserApiKey.status == ApiKeyStatus.active)
        )
    )
    return bool(found)


def normalized_key(plaintext: str) -> str:
    """The key without surrounding spaces; 422 for something that cannot be a key (the
    message never quotes it)."""
    key = plaintext.strip()
    register_secret(key)
    if not KEY_MIN_CHARS <= len(key) <= KEY_MAX_CHARS or not _KEY_SHAPE.match(key):
        raise InvalidInputError(
            f"That does not look like an API key ({KEY_MIN_CHARS}-{KEY_MAX_CHARS} characters, "
            "no spaces). Copy it again from Google AI Studio."
        )
    return key


async def acknowledge_terms(session: AsyncSession, user: User, version: str) -> User:
    """Record the user's acknowledgement of the current Gemini terms; commits. An older
    version is `409` (the page shows the current text)."""
    if version != GEMINI_TERMS_VERSION:
        raise InvalidTransitionError(
            "These terms have changed; read the current version and confirm again.",
            {"current_version": GEMINI_TERMS_VERSION},
        )
    if not has_acknowledged_terms(user):
        user.acknowledgements.append(
            UserAcknowledgement(
                kind=AcknowledgementKind.gemini_terms,
                version=GEMINI_TERMS_VERSION,
                acknowledged_at=_now(),
            )
        )
        await session.commit()
    return user


async def _check_can_change_key(session: AsyncSession, user_id: uuid.UUID) -> None:
    if await has_provider_work_in_progress(session, user_id):
        raise InvalidTransitionError(
            "Wait until your running generations finish: they are paid with your current key.",
            {"reason": "generation_in_progress"},
        )


async def check_key_with_provider(validator: KeyValidator, key: str) -> None:
    """The free check; 422 when Google rejects the key (its HTTP status in `details`). A
    provider that cannot be reached propagates (502), and nothing is saved."""
    try:
        await validator.validate(SecretStr(key))
    except ProviderPermanentError as error:
        status_code = error.details.get("status_code")
        if status_code in _REJECTED_STATUS_CODES:
            raise InvalidInputError(
                "Google did not accept this key. Check that you copied all of it and that "
                "the Gemini API is enabled for its project.",
                {"status_code": status_code},
            ) from None
        raise


@dataclass(frozen=True)
class KeyChange:
    """A saved or removed key: the active key now (None after removal), how many voices
    were replaced because the new key cannot reach them, and what became stale."""

    key: UserApiKey | None
    replaced_voices: int
    invalidations: list[Invalidation]


async def save_key(
    session: AsyncSession,
    user: User,
    plaintext: str,
    *,
    validator: KeyValidator,
    master_keys: MasterKeys | None,
    designer_for: Callable[[SecretStr], VoiceDesigner],
    tts_providers: TtsProviders,
) -> KeyChange:
    """Validate, seal, and store the user's key as their active key; commits. Designed
    voices of the previous key (or of the server's development key) that the new key
    cannot reach are released or replaced (`api_key_voices`); the previous key retires."""
    key = normalized_key(plaintext)
    if not has_acknowledged_terms(user):
        raise TermsNotAcknowledgedError(
            "Read and accept the Gemini terms before saving a key.",
            {"current_version": GEMINI_TERMS_VERSION},
        )
    if master_keys is None:
        raise InvalidTransitionError(
            "This server cannot store keys yet: ENCRYPTION_MASTER_KEYS is not configured.",
            {"reason": "encryption_not_configured"},
        )
    await _check_can_change_key(session, user.id)
    previous = await active_key(session, user.id)
    voice_ids = [
        voice.voice_id
        for voice in await voices_of_key(
            session,
            user.id,
            previous.id if previous is not None else None,
            include_development_key=True,
        )
    ]
    # The free calls happen before any lock is taken (they wait on Google).
    await session.commit()
    await check_key_with_provider(validator, key)
    reachable = await reachable_voice_ids(designer_for(SecretStr(key)), voice_ids)

    await session.scalar(select(User).where(User.id == user.id).with_for_update())
    await _check_can_change_key(session, user.id)
    previous = await active_key(session, user.id)
    row_id = uuid.uuid4()
    sealed = seal(key, associated_data=associated_data(row_id, user.id), master_keys=master_keys)
    if previous is not None:
        # The one-active-key index: the old key retires before the new one is added.
        set_api_key_status(previous, ApiKeyStatus.retiring, now=_now())
        await session.flush()
    stored = UserApiKey(
        id=row_id,
        user_id=user.id,
        ciphertext=sealed.ciphertext,
        nonce=sealed.nonce,
        wrapped_data_key=sealed.wrapped_data_key,
        master_key_id=sealed.master_key_id,
        last4=key[-4:],
        validated_at=_now(),
    )
    session.add(stored)
    await session.flush()
    voices = await voices_of_key(
        session,
        user.id,
        previous.id if previous is not None else None,
        include_development_key=True,
    )
    replaced, invalidations = await move_voices_to_key(
        session,
        user.id,
        voices,
        reachable=reachable,
        new_key_id=row_id,
        tts_providers=tts_providers,
    )
    if previous is not None:
        await destroy_if_unused(session, previous)
    await session.commit()
    logger.info(
        "User %s saved a Gemini key (key %s; %d voice(s) replaced)", user.id, row_id, replaced
    )
    return KeyChange(key=stored, replaced_voices=replaced, invalidations=invalidations)


async def delete_key(
    session: AsyncSession, user: User, *, tts_providers: TtsProviders
) -> KeyChange:
    """Remove the user's active key; commits. Its designed voices can no longer be used:
    candidates are released, voices in use are replaced (`api_key_voices`), and the key
    retires until they are deleted on Google. 404 when they have none."""
    await session.scalar(select(User).where(User.id == user.id).with_for_update())
    await _check_can_change_key(session, user.id)
    current = await active_key(session, user.id)
    if current is None:
        raise NotFoundError("You have no saved key.")
    set_api_key_status(current, ApiKeyStatus.retiring, now=_now())
    voices = await voices_of_key(session, user.id, current.id, include_development_key=False)
    replaced, invalidations = await move_voices_to_key(
        session, user.id, voices, reachable=set(), new_key_id=None, tts_providers=tts_providers
    )
    await destroy_if_unused(session, current)
    await session.commit()
    logger.info("User %s removed their Gemini key (key %s)", user.id, current.id)
    return KeyChange(key=None, replaced_voices=replaced, invalidations=invalidations)


async def retire_for_platform(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    platform_designer: VoiceDesigner,
    tts_providers: TtsProviders,
) -> int:
    """M42: retire the user's own key. Its designed voices move to the platform's key: the
    ones the platform's Google project can use are rebound (`api_key_id` null), the others
    released or replaced visibly (reason `platform_key`). The key retires until its voices
    are deleted on Google (the sweep). Returns how many voices were replaced; commits.
    No-op without an active key."""
    current = await active_key(session, user_id)
    if current is None:
        return 0
    voice_ids = [
        voice.voice_id
        for voice in await voices_of_key(
            session, user_id, current.id, include_development_key=False
        )
    ]
    # The free lookups happen before any lock is taken.
    await session.commit()
    reachable = await reachable_voice_ids(platform_designer, voice_ids)
    await session.scalar(select(User).where(User.id == user_id).with_for_update())
    current = await active_key(session, user_id)
    if current is None:
        await session.commit()
        return 0
    voices = await voices_of_key(session, user_id, current.id, include_development_key=False)
    for voice in voices:
        if voice.voice_id in reachable:
            voice.api_key_id = None
    replaced, _ = await move_voices_to_key(
        session,
        user_id,
        [voice for voice in voices if voice.voice_id not in reachable],
        reachable=set(),
        new_key_id=None,
        tts_providers=tts_providers,
        reason=VoiceReplacementReason.platform_key,
    )
    set_api_key_status(current, ApiKeyStatus.retiring, now=_now())
    await destroy_if_unused(session, current)
    await session.commit()
    logger.info(
        "User %s key %s retired for the platform key (%d replaced)", user_id, current.id, replaced
    )
    return replaced


async def has_live_voices(session: AsyncSession, api_key_id: uuid.UUID) -> bool:
    """Designed voices made with this key that are not deleted on Google yet."""
    found = await session.scalar(
        select(
            exists().where(
                DesignedVoice.api_key_id == api_key_id,
                DesignedVoice.status != DesignedVoiceStatus.deleted,
            )
        )
    )
    return bool(found)


async def destroy_if_unused(session: AsyncSession, key: UserApiKey) -> None:
    """A retiring key is kept (encrypted) while designed voices made with it still exist on
    Google, so they can be deleted with it; otherwise it is destroyed now."""
    if not await has_live_voices(session, key.id):
        await session.delete(key)


async def destroy_retired_keys(session: AsyncSession) -> int:
    """Delete every retiring key whose designed voices are all gone; returns how many.
    The caller commits."""
    retiring = await session.scalars(
        select(UserApiKey).where(UserApiKey.status == ApiKeyStatus.retiring)
    )
    destroyed = 0
    for key in retiring:
        if not await has_live_voices(session, key.id):
            await session.delete(key)
            destroyed += 1
    return destroyed


def decrypt(key: UserApiKey, master_keys: MasterKeys) -> ResolvedKey:
    sealed = SealedSecret(
        ciphertext=key.ciphertext,
        nonce=key.nonce,
        wrapped_data_key=key.wrapped_data_key,
        master_key_id=key.master_key_id,
    )
    plaintext = open_sealed(
        sealed, associated_data=associated_data(key.id, key.user_id), master_keys=master_keys
    )
    register_secret(plaintext)
    return ResolvedKey(api_key_id=key.id, secret=SecretStr(plaintext))


async def resolve_active_key(
    session: AsyncSession, owner_id: uuid.UUID, master_keys: MasterKeys | None
) -> ResolvedKey | None:
    """The owner's active key, decrypted; None without one (or without master keys)."""
    key = await active_key(session, owner_id)
    if key is None or master_keys is None:
        return None
    return decrypt(key, master_keys)


async def resolve_key_by_id(
    session: AsyncSession, api_key_id: uuid.UUID, master_keys: MasterKeys | None
) -> ResolvedKey | None:
    """A key by id (active or retiring), decrypted; None when it is gone."""
    key = await session.get(UserApiKey, api_key_id)
    if key is None or master_keys is None:
        return None
    return decrypt(key, master_keys)


async def resolve_owner_key(
    session: AsyncSession,
    owner_id: uuid.UUID,
    *,
    settings: Settings,
    master_keys: MasterKeys | None,
) -> ResolvedKey | None:
    """The key a job of `owner_id` is paid with: their active key; in development, without
    one, the server's development key; otherwise None. Never another user's key."""
    resolved = await resolve_active_key(session, owner_id, master_keys)
    if resolved is not None:
        return resolved
    development_key = server_key(settings)
    if development_key.get_secret_value():
        register_secret(development_key.get_secret_value())
        return ResolvedKey(api_key_id=None, secret=development_key)
    return None


def voice_designer_lookup(
    settings: Settings, master_keys: MasterKeys | None
) -> Callable[[AsyncSession, uuid.UUID | None], Awaitable[VoiceDesigner]]:
    """For the voice sweep: the designer that can delete a voice made with a given key
    (active or retiring); None is the server's development key. A key that is gone (or
    unreadable) gives an unavailable designer, so the deletion is retried and then left for
    manual cleanup."""

    async def designer_for(session: AsyncSession, api_key_id: uuid.UUID | None) -> VoiceDesigner:
        if api_key_id is None:
            return create_voice_designer(settings, server_key(settings))
        try:
            resolved = await resolve_key_by_id(session, api_key_id, master_keys)
        except EnvelopeError:
            resolved = None
        return create_voice_designer(
            settings, resolved.secret if resolved is not None else SecretStr("")
        )

    return designer_for
