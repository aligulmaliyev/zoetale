"""Designed voices live in the Google project of the key that made them (M22): a new key
of the same project keeps them; a key of another project (or no key) replaces them
visibly; and the sweep deletes each with the key that made it, then destroys the key."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    ApiKeyStatus,
    ContentStatus,
    DesignedVoiceStatus,
    ProjectStage,
    VoiceReplacementReason,
)
from app.db.models.asset import LineAudioAsset
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.user import User
from app.db.models.user_api_key import UserApiKey
from app.db.models.voice_replacement import VoiceReplacement
from app.providers.gemini_voice_design import GeminiVoiceDesigner, UnavailableVoiceDesigner
from app.providers.gemini_voices import is_gemini_voice_id
from app.services.api_key_service import voice_designer_lookup
from app.services.voice_design_service import sweep_designed_voices
from tests.accounts import (
    OTHER_KEY,
    PLAIN_KEY,
    accept_terms,
    account_client,
    account_settings,
    csrf,
    save_key,
    sign_in,
)
from tests.factories import make_completed_episode, make_completed_project
from tests.fakes.providers import FakeVoiceDesigner

DESIGNED = "voice_designedforada"


@dataclass
class World:
    api: AsyncClient
    designer: FakeVoiceDesigner
    user_id: uuid.UUID
    first_key_id: uuid.UUID
    ada: Character
    episode: Project
    voice: DesignedVoice


async def _keys(db_session: AsyncSession, user_id: uuid.UUID) -> dict[str, ApiKeyStatus]:
    rows = await db_session.scalars(select(UserApiKey).where(UserApiKey.user_id == user_id))
    return {row.last4: row.status for row in rows}


async def _build(api: AsyncClient, db_session: AsyncSession, designer: FakeVoiceDesigner) -> World:
    me = await sign_in(api)
    user_id = uuid.UUID(str(me["id"]))
    await accept_terms(api)
    await save_key(api, PLAIN_KEY)
    first_key_id = await db_session.scalar(
        select(UserApiKey.id).where(UserApiKey.user_id == user_id)
    )
    assert first_key_id is not None
    series, episode, ada, _ = make_completed_episode()
    series.owner_id = episode.owner_id = user_id
    episode.stage = ProjectStage.render
    ada.voice_name = DESIGNED
    db_session.add_all([series, episode])
    await db_session.flush()
    voice = DesignedVoice(
        owner_id=user_id,
        voice_id=DESIGNED,
        prompt="A calm otter.",
        status=DesignedVoiceStatus.in_use,
        series_id=series.id,
        character_id=ada.id,
        api_key_id=first_key_id,
    )
    db_session.add(voice)
    await db_session.flush()
    return World(api, designer, user_id, first_key_id, ada, episode, voice)


@pytest.fixture
async def world(db_session: AsyncSession) -> AsyncIterator[World]:
    designer = FakeVoiceDesigner(known_voices=set())
    async with account_client(db_session, account_settings(), designer=designer) as api:
        yield await _build(api, db_session, designer)


async def _ada_line_audio(db_session: AsyncSession, ada: Character) -> list[ContentStatus]:
    statuses = await db_session.scalars(
        select(LineAudioAsset.status)
        .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
        .where(DialogueLine.character_id == ada.id, LineAudioAsset.is_current)
    )
    return list(statuses)


async def test_a_key_of_the_same_project_keeps_the_voices(db_session: AsyncSession) -> None:
    designer = FakeVoiceDesigner()
    async with account_client(db_session, account_settings(), designer=designer) as api:
        world = await _build(api, db_session, designer)
        change = await save_key(api, OTHER_KEY)

    await db_session.refresh(world.voice)
    await db_session.refresh(world.ada)
    assert change["replaced_voice_count"] == 0 and change["invalidations"] == []
    assert designer.looked_up == [DESIGNED]
    assert world.ada.voice_name == DESIGNED
    assert world.voice.status is DesignedVoiceStatus.in_use
    assert world.voice.api_key_id not in (None, world.first_key_id)
    assert await _keys(db_session, world.user_id) == {OTHER_KEY[-4:]: ApiKeyStatus.active}


async def test_a_key_of_another_project_replaces_the_voice_visibly(
    world: World, db_session: AsyncSession
) -> None:
    change = await save_key(world.api, OTHER_KEY)

    await db_session.refresh(world.ada)
    await db_session.refresh(world.voice)
    assert change["replaced_voice_count"] == 1
    assert world.ada.voice_name != DESIGNED and is_gemini_voice_id(world.ada.voice_name)
    assert world.ada.voice_design_prompt is None
    (replacement,) = (
        await db_session.scalars(
            select(VoiceReplacement).where(VoiceReplacement.owner_id == world.user_id)
        )
    ).all()
    assert replacement.reason is VoiceReplacementReason.api_key_changed
    assert (replacement.character_name, replacement.previous_voice) == ("Ada", DESIGNED)
    assert replacement.new_voice == world.ada.voice_name
    invalidations = change["invalidations"]
    assert isinstance(invalidations, list)
    assert "line_audio" in {item["item_type"] for item in invalidations}
    assert set(await _ada_line_audio(db_session, world.ada)) == {ContentStatus.draft}
    assert world.voice.status is DesignedVoiceStatus.released
    assert world.voice.api_key_id == world.first_key_id
    assert await _keys(db_session, world.user_id) == {
        PLAIN_KEY[-4:]: ApiKeyStatus.retiring,
        OTHER_KEY[-4:]: ApiKeyStatus.active,
    }


async def test_the_sweep_deletes_with_the_old_key_then_destroys_it(
    world: World, db_session: AsyncSession
) -> None:
    await save_key(world.api, OTHER_KEY)
    used_keys: list[uuid.UUID | None] = []
    deleting = FakeVoiceDesigner()

    async def designer_for(
        _session: AsyncSession, api_key_id: uuid.UUID | None
    ) -> FakeVoiceDesigner:
        used_keys.append(api_key_id)
        return deleting

    on_this_connection = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    deleted = await sweep_designed_voices(
        on_this_connection,
        designer_for,
        max_attempts=3,
        candidate_max_age_days=7,
        base_delay_seconds=60,
    )

    assert deleted == 1 and deleting.deleted == [DESIGNED]
    assert used_keys == [world.first_key_id]
    assert await _keys(db_session, world.user_id) == {OTHER_KEY[-4:]: ApiKeyStatus.active}


async def test_an_open_candidate_of_another_project_is_released(
    world: World, db_session: AsyncSession
) -> None:
    candidate = DesignedVoice(
        owner_id=world.user_id,
        voice_id="voice_candidate",
        prompt="x",
        status=DesignedVoiceStatus.candidate,
        api_key_id=world.first_key_id,
    )
    db_session.add(candidate)
    await db_session.flush()

    await save_key(world.api, OTHER_KEY)

    await db_session.refresh(candidate)
    assert candidate.status is DesignedVoiceStatus.released
    assert candidate.api_key_id == world.first_key_id


async def test_narrators_with_the_voice_are_replaced_too(
    world: World, db_session: AsyncSession
) -> None:
    completed = make_completed_project()
    completed.owner_id = world.user_id
    completed.voice_name = DESIGNED
    db_session.add(completed)
    series = await db_session.get(type(world.episode.series), world.episode.series_id)
    assert series is not None
    series.voice_name = DESIGNED
    await db_session.flush()

    change = await save_key(world.api, OTHER_KEY)

    await db_session.refresh(completed)
    await db_session.refresh(series)
    assert change["replaced_voice_count"] == 3
    assert is_gemini_voice_id(completed.voice_name or "") and completed.voice_name != DESIGNED
    assert is_gemini_voice_id(series.voice_name) and series.voice_name != DESIGNED
    # A completed narration project keeps its approved audio (frozen).
    assert {scene.current_audio.status for scene in completed.scenes if scene.current_audio} == {
        ContentStatus.approved
    }
    reasons = (
        await db_session.scalars(
            select(VoiceReplacement.reason).where(VoiceReplacement.owner_id == world.user_id)
        )
    ).all()
    assert set(reasons) == {VoiceReplacementReason.api_key_changed} and len(reasons) == 3


async def test_removing_the_key_replaces_its_voices(world: World, db_session: AsyncSession) -> None:
    removed = await world.api.delete("/account/api-key", headers=csrf(world.api))

    assert removed.status_code == 200, removed.text
    assert removed.json()["has_key"] is False and removed.json()["replaced_voice_count"] == 1
    await db_session.refresh(world.ada)
    await db_session.refresh(world.voice)
    assert world.ada.voice_name != DESIGNED
    assert world.voice.status is DesignedVoiceStatus.released
    assert await _keys(db_session, world.user_id) == {PLAIN_KEY[-4:]: ApiKeyStatus.retiring}
    assert world.designer.looked_up == []


async def test_voices_of_the_development_key_are_checked_at_the_first_key(
    db_session: AsyncSession,
) -> None:
    designer = FakeVoiceDesigner(known_voices=set())
    async with account_client(db_session, account_settings(), designer=designer) as api:
        me = await sign_in(api)
        user_id = uuid.UUID(str(me["id"]))
        series, episode, ada, _ = make_completed_episode()
        series.owner_id = episode.owner_id = user_id
        ada.voice_name = DESIGNED
        db_session.add_all([series, episode])
        await db_session.flush()
        db_session.add(
            DesignedVoice(
                owner_id=user_id,
                voice_id=DESIGNED,
                prompt="x",
                status=DesignedVoiceStatus.in_use,
                series_id=series.id,
                character_id=ada.id,
            )
        )
        await db_session.flush()
        await accept_terms(api)
        change = await save_key(api, PLAIN_KEY)

    assert designer.looked_up == [DESIGNED] and change["replaced_voice_count"] == 1
    await db_session.refresh(ada)
    assert ada.voice_name != DESIGNED


async def test_another_users_voices_are_never_touched(
    world: World, db_session: AsyncSession
) -> None:
    stranger = DesignedVoice(
        owner_id=uuid.uuid4(),
        voice_id="voice_of_a_stranger",
        prompt="x",
        status=DesignedVoiceStatus.candidate,
    )
    db_session.add(User(id=stranger.owner_id, email="stranger@example.com"))
    await db_session.flush()
    db_session.add(stranger)
    await db_session.flush()

    await save_key(world.api, OTHER_KEY)

    await db_session.refresh(stranger)
    assert stranger.status is DesignedVoiceStatus.candidate and stranger.api_key_id is None
    assert world.designer.looked_up == [DESIGNED]


async def test_the_sweep_builds_each_designer_with_the_key_that_made_the_voice(
    world: World, db_session: AsyncSession
) -> None:
    settings = account_settings(gemini_api_key=SecretStr("dev-server-key-0123456789"))
    lookup = voice_designer_lookup(settings, settings.master_keys())

    with_key = await lookup(db_session, world.first_key_id)
    development = await lookup(db_session, None)
    gone = await lookup(db_session, uuid.uuid4())

    assert isinstance(with_key, GeminiVoiceDesigner)
    assert with_key._client._api_client.api_key == PLAIN_KEY
    assert isinstance(development, GeminiVoiceDesigner)
    assert development._client._api_client.api_key == "dev-server-key-0123456789"
    assert isinstance(gone, UnavailableVoiceDesigner)
