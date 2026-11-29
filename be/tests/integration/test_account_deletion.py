"""Deleting an account (M22): the work and files go at once, sign-in stops, designed
voices are deleted on Google with the user's key, then the key and every remaining row."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    ApiKeyStatus,
    CostKind,
    DesignedVoiceStatus,
    JobStatus,
    JobType,
    UserStatus,
    VoiceReplacementReason,
)
from app.db.models.designed_voice import DesignedVoice
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.user import User
from app.db.models.user_api_key import UserApiKey
from app.db.models.voice_replacement import VoiceReplacement
from app.services.account_service import finish_account_deletions
from app.services.voice_design_service import sweep_designed_voices
from app.storage.local import LocalStorage, project_dir_path, series_dir_path
from tests.accounts import accept_terms, account_client, account_settings, csrf, save_key, sign_in
from tests.factories import make_completed_episode, make_completed_project
from tests.fakes.providers import FakeVoiceDesigner

ADA = "ada@example.com"


@dataclass
class Account:
    api: AsyncClient
    user_id: uuid.UUID
    key_id: uuid.UUID
    series_id: uuid.UUID
    project_ids: list[uuid.UUID]


async def _make_account(
    api: AsyncClient, db_session: AsyncSession, storage: LocalStorage, email: str
) -> Account:
    me = await sign_in(api, email)
    user_id = uuid.UUID(str(me["id"]))
    await accept_terms(api)
    await save_key(api)
    key_id = await db_session.scalar(select(UserApiKey.id).where(UserApiKey.user_id == user_id))
    assert key_id is not None
    series, episode, ada, _ = make_completed_episode()
    narration = make_completed_project()
    for row in (series, episode, narration):
        row.owner_id = user_id
    db_session.add_all([series, episode, narration])
    await db_session.flush()
    db_session.add_all(
        [
            DesignedVoice(
                owner_id=user_id,
                voice_id=f"voice_{user_id.hex[:12]}",
                prompt="calm",
                status=DesignedVoiceStatus.in_use,
                series_id=series.id,
                character_id=ada.id,
                api_key_id=key_id,
            ),
            GenerationCost(
                owner_id=user_id,
                series_id=series.id,
                job_id=uuid.uuid4(),
                kind=CostKind.text,
                provider="gemini",
                model="text-model",
                units={},
                cost_usd=Decimal("0.01"),
            ),
            VoiceReplacement(
                owner_id=user_id,
                series_id=series.id,
                previous_voice="a",
                new_voice="b",
                reason=VoiceReplacementReason.api_key_changed,
            ),
        ]
    )
    await db_session.flush()
    for project_id in (episode.id, narration.id):
        await storage.write_bytes(f"{project_dir_path(project_id)}/file.bin", b"x")
    await storage.write_bytes(f"{series_dir_path(series.id)}/file.bin", b"x")
    return Account(api, user_id, key_id, series.id, [episode.id, narration.id])


@pytest.fixture
async def accounts(
    db_session: AsyncSession, storage: LocalStorage
) -> AsyncIterator[tuple[Account, Account]]:
    settings = account_settings()
    async with (
        account_client(db_session, settings, storage=storage) as ada_api,
        account_client(db_session, settings, storage=storage) as max_api,
    ):
        ada = await _make_account(ada_api, db_session, storage, ADA)
        max_ = await _make_account(max_api, db_session, storage, "max@example.com")
        yield ada, max_


async def _delete(account: Account, email: str = ADA) -> int:
    response = await account.api.request(
        "DELETE", "/account", json={"confirm_email": email}, headers=csrf(account.api)
    )
    return response.status_code


async def _count(db_session: AsyncSession, model: type, user_id: uuid.UUID) -> int:
    column = model.user_id if model is UserApiKey else model.owner_id  # type: ignore[attr-defined]
    return int(await db_session.scalar(select(func.count()).where(column == user_id)) or 0)


async def test_a_wrong_email_deletes_nothing(
    accounts: tuple[Account, Account], db_session: AsyncSession
) -> None:
    ada, _ = accounts

    assert await _delete(ada, "someone@example.com") == 422
    assert await _count(db_session, Project, ada.user_id) == 2


async def test_running_work_blocks_the_deletion(
    accounts: tuple[Account, Account], db_session: AsyncSession
) -> None:
    ada, _ = accounts
    db_session.add(
        Job(
            owner_id=ada.user_id,
            series_id=ada.series_id,
            job_type=JobType.render_compilation,
            status=JobStatus.running,
        )
    )
    await db_session.flush()

    assert await _delete(ada) == 409
    assert await _count(db_session, Series, ada.user_id) == 1


async def test_the_work_and_files_go_at_once_and_sign_in_stops(
    accounts: tuple[Account, Account], db_session: AsyncSession, storage: LocalStorage
) -> None:
    ada, max_ = accounts

    assert await _delete(ada) == 202

    assert (await ada.api.get("/auth/me")).status_code == 401
    again = await ada.api.post("/auth/dev-login", json={"email": ADA})
    assert again.status_code == 403
    assert again.json()["error"]["details"]["reason"] == "deleting"
    user = await db_session.get(User, ada.user_id, populate_existing=True)
    assert user is not None and user.status is UserStatus.deleting
    assert await _count(db_session, Project, ada.user_id) == 0
    assert await _count(db_session, Series, ada.user_id) == 0
    for project_id in ada.project_ids:
        assert not storage.resolve(project_dir_path(project_id)).exists()
    assert not storage.resolve(series_dir_path(ada.series_id)).exists()
    voice = await db_session.scalar(
        select(DesignedVoice).where(DesignedVoice.owner_id == ada.user_id)
    )
    assert voice is not None and voice.status is DesignedVoiceStatus.released
    key = await db_session.get(UserApiKey, ada.key_id, populate_existing=True)
    assert key is not None and key.status is ApiKeyStatus.retiring
    # The other user is untouched.
    assert await _count(db_session, Project, max_.user_id) == 2
    assert (await max_.api.get("/auth/me")).status_code == 200
    for project_id in max_.project_ids:
        assert storage.resolve(project_dir_path(project_id)).exists()


async def test_the_voices_go_with_the_users_key_then_every_row(
    accounts: tuple[Account, Account], db_session: AsyncSession
) -> None:
    ada, max_ = accounts
    assert await _delete(ada) == 202
    deleting = FakeVoiceDesigner()
    used_keys: list[uuid.UUID | None] = []

    async def designer_for(
        _session: AsyncSession, api_key_id: uuid.UUID | None
    ) -> FakeVoiceDesigner:
        used_keys.append(api_key_id)
        return deleting

    on_this_connection = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert await finish_account_deletions(db_session) == 0
    await sweep_designed_voices(
        on_this_connection,
        designer_for,
        max_attempts=3,
        candidate_max_age_days=7,
        base_delay_seconds=60,
    )

    assert used_keys == [ada.key_id] and deleting.deleted == [f"voice_{ada.user_id.hex[:12]}"]
    assert await finish_account_deletions(db_session) == 1
    for model in (UserApiKey, GenerationCost, Job, VoiceReplacement, DesignedVoice):
        assert await _count(db_session, model, ada.user_id) == 0
    assert await db_session.get(User, ada.user_id, populate_existing=True) is None
    assert await _count(db_session, DesignedVoice, max_.user_id) == 1
    assert await _count(db_session, UserApiKey, max_.user_id) == 1


async def test_an_account_without_voices_is_removed_at_the_next_sweep(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    async with account_client(db_session, account_settings(), storage=storage) as api:
        me = await sign_in(api)
        await accept_terms(api)
        await save_key(api)
        response = await api.request(
            "DELETE", "/account", json={"confirm_email": ADA}, headers=csrf(api)
        )
    user_id = uuid.UUID(str(me["id"]))

    assert response.status_code == 202
    assert await _count(db_session, UserApiKey, user_id) == 0
    assert await finish_account_deletions(db_session) == 1
    assert await db_session.get(User, user_id, populate_existing=True) is None
