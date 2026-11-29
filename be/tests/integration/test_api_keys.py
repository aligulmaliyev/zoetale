"""A user's own Gemini key (M22), kept since M42 only for keys saved before: envelope
encryption at rest, only the last four characters shown, replacing and removing it, and
retiring it. Saving one over HTTP is 410 (`test_platform_pays.py`)."""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ApiKeyStatus, DesignedVoiceStatus, JobStatus, JobType
from app.db.models.designed_voice import DesignedVoice
from app.db.models.job import Job
from app.db.models.user_api_key import UserApiKey
from app.legal.terms import GEMINI_TERMS_VERSION
from app.services import api_key_service
from tests.accounts import (
    OTHER_KEY,
    PLAIN_KEY,
    FakeKeyValidator,
    accept_terms,
    account_client,
    account_settings,
    csrf,
    save_key,
    sign_in,
)
from tests.factories import make_series
from tests.fakes.providers import FakeVoiceDesigner


@pytest.fixture
def validator() -> FakeKeyValidator:
    return FakeKeyValidator()


@pytest.fixture
async def api(db_session: AsyncSession, validator: FakeKeyValidator) -> AsyncIterator[AsyncClient]:
    async with account_client(db_session, account_settings(), validator=validator) as client:
        await sign_in(client)
        yield client


async def _user_id(client: AsyncClient) -> uuid.UUID:
    return uuid.UUID(str((await client.get("/auth/me")).json()["id"]))


async def _stored_keys(db_session: AsyncSession, user_id: uuid.UUID) -> list[UserApiKey]:
    return list(
        (await db_session.scalars(select(UserApiKey).where(UserApiKey.user_id == user_id))).all()
    )


# --- Terms --------------------------------------------------------------------------------


async def test_the_terms_are_versioned_and_acknowledged(api: AsyncClient) -> None:
    terms = (await api.get("/account/gemini-terms")).json()

    assert terms["version"] == GEMINI_TERMS_VERSION and terms["is_acknowledged"] is False
    assert "18 years of age or older" in terms["text"]
    assert "European Economic Area" in terms["text"]
    assert "human reviewers may read them" in terms["text"]
    await accept_terms(api)
    assert (await api.get("/account/gemini-terms")).json()["is_acknowledged"] is True
    assert (await api.get("/auth/me")).json()["has_acknowledged_gemini_terms"] is True


async def test_an_older_terms_version_is_refused(api: AsyncClient) -> None:
    response = await api.post(
        "/account/gemini-terms/acknowledge", json={"version": "2000-01-01"}, headers=csrf(api)
    )

    assert response.status_code == 409
    assert response.json()["error"]["details"]["current_version"] == GEMINI_TERMS_VERSION


# --- Saving a key -----------------------------------------------------------------------------


async def test_a_saved_key_shows_only_its_last_four_characters(
    api: AsyncClient, validator: FakeKeyValidator, db_session: AsyncSession
) -> None:
    await accept_terms(api)

    saved = await save_key(api)

    assert saved["has_key"] is True and saved["last4"] == PLAIN_KEY[-4:]
    assert PLAIN_KEY not in str(saved)
    assert validator.checked == [PLAIN_KEY]
    shown = (await api.get("/account/api-key")).json()
    assert shown["last4"] == PLAIN_KEY[-4:] and PLAIN_KEY not in str(shown)
    assert (await api.get("/auth/me")).json()["has_api_key"] is True


async def test_the_key_is_stored_encrypted(api: AsyncClient, db_session: AsyncSession) -> None:
    await accept_terms(api)
    await save_key(api)
    (stored,) = await _stored_keys(db_session, await _user_id(api))

    for part in (stored.ciphertext, stored.nonce, stored.wrapped_data_key):
        assert PLAIN_KEY.encode() not in part
    assert stored.master_key_id == "k1" and stored.last4 == PLAIN_KEY[-4:]
    master_keys = account_settings().master_keys()
    resolved = await api_key_service.resolve_active_key(db_session, stored.user_id, master_keys)
    assert resolved is not None and resolved.secret.get_secret_value() == PLAIN_KEY
    assert PLAIN_KEY not in repr(resolved) and PLAIN_KEY not in repr(stored)


async def test_surrounding_spaces_are_removed(
    api: AsyncClient, validator: FakeKeyValidator
) -> None:
    await accept_terms(api)

    saved = await save_key(api, f"  {PLAIN_KEY}\n")

    assert validator.checked == [PLAIN_KEY] and saved["last4"] == PLAIN_KEY[-4:]


# --- Replacing and removing -------------------------------------------------------------------


async def test_a_replaced_key_without_voices_is_destroyed(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await accept_terms(api)
    await save_key(api)

    replaced = await save_key(api, OTHER_KEY)

    assert replaced["last4"] == OTHER_KEY[-4:]
    keys = await _stored_keys(db_session, await _user_id(api))
    assert [(key.status, key.last4) for key in keys] == [(ApiKeyStatus.active, OTHER_KEY[-4:])]


async def test_a_replaced_key_with_live_voices_retires(
    db_session: AsyncSession, validator: FakeKeyValidator
) -> None:
    """The new key belongs to another project: the old key's voice stays with it."""
    other_project = FakeVoiceDesigner(known_voices=set())
    async with account_client(
        db_session, account_settings(), validator=validator, designer=other_project
    ) as api:
        await sign_in(api)
        await _retire_with_a_live_voice(api, db_session)
    assert other_project.looked_up == ["voice_live"]


async def _retire_with_a_live_voice(api: AsyncClient, db_session: AsyncSession) -> None:
    await accept_terms(api)
    await save_key(api)
    user_id = await _user_id(api)
    (first,) = await _stored_keys(db_session, user_id)
    db_session.add(
        DesignedVoice(
            owner_id=user_id,
            voice_id="voice_live",
            prompt="calm",
            status=DesignedVoiceStatus.released,
            api_key_id=first.id,
        )
    )
    await db_session.flush()

    await save_key(api, OTHER_KEY)

    keys = {key.last4: key.status for key in await _stored_keys(db_session, user_id)}
    assert keys == {PLAIN_KEY[-4:]: ApiKeyStatus.retiring, OTHER_KEY[-4:]: ApiKeyStatus.active}


async def _queue_job(db_session: AsyncSession, user_id: uuid.UUID, job_type: JobType) -> None:
    series = make_series()
    series.owner_id = user_id
    db_session.add(series)
    await db_session.flush()
    db_session.add(
        Job(owner_id=user_id, series_id=series.id, job_type=job_type, status=JobStatus.queued)
    )
    await db_session.flush()


async def test_free_work_does_not_block_a_key_change(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await accept_terms(api)
    await save_key(api)
    await _queue_job(db_session, await _user_id(api), JobType.export_series_zip)

    assert (await save_key(api, OTHER_KEY))["last4"] == OTHER_KEY[-4:]


async def test_a_removed_key_is_gone(api: AsyncClient, db_session: AsyncSession) -> None:
    await accept_terms(api)
    await save_key(api)

    removed = await api.delete("/account/api-key", headers=csrf(api))

    assert removed.status_code == 200 and removed.json()["has_key"] is False
    assert (await api.get("/account/api-key")).json()["has_key"] is False
    assert await _stored_keys(db_session, await _user_id(api)) == []
    assert (await api.delete("/account/api-key", headers=csrf(api))).status_code == 404


async def test_each_user_sees_only_their_own_key(
    db_session: AsyncSession, validator: FakeKeyValidator
) -> None:
    settings = account_settings()
    async with (
        account_client(db_session, settings, validator=validator) as ada,
        account_client(db_session, settings, validator=validator) as max_,
    ):
        await sign_in(ada, "ada@example.com")
        await sign_in(max_, "max@example.com")
        await accept_terms(ada)
        await save_key(ada)

        assert (await max_.get("/account/api-key")).json()["has_key"] is False
        assert (await max_.get("/auth/me")).json()["has_api_key"] is False
        assert (await max_.delete("/account/api-key", headers=csrf(max_))).status_code == 404
        assert (await ada.get("/account/api-key")).json()["has_key"] is True


async def test_a_ciphertext_moved_to_another_user_does_not_decrypt(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    await accept_terms(api)
    await save_key(api)
    (stored,) = await _stored_keys(db_session, await _user_id(api))
    master_keys = account_settings().master_keys()
    assert master_keys is not None
    stored.user_id = uuid.uuid4()

    from app.security.envelope import EnvelopeError

    with pytest.raises(EnvelopeError):
        api_key_service.decrypt(stored, master_keys)
