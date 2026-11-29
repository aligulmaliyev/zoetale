"""Voice Design: candidates ("Use this voice" / "Discard"), limits, release of unused
voices, and the cleanup sweep. Only fakes: no call ever reaches Google."""

import dataclasses
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    ContentStatus,
    DesignedVoiceStatus,
    JobStatus,
    ProjectStage,
    TtsProviderName,
)
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.job import Job
from app.db.models.series import Series
from app.errors import InvalidTransitionError, ProviderPermanentError, ProviderTransientError
from app.services import voice_design_service
from app.services.project_loading import get_character
from app.services.state_machine import set_job_status
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, designed_voice_sample_path
from app.workers.handlers import JobContext, handle_design_voice
from tests.conftest import set_voice_design_reason
from tests.factories import (
    TEST_OWNER_ID,
    add_cartoon_scene,
    add_character,
    add_line,
    add_line_audio,
    make_api_key,
    make_episode,
    make_series,
)
from tests.fakes.providers import (
    FakeTtsProvider,
    FakeVoiceDesigner,
    fake_tts_providers,
)
from tests.integration.series_support import body_of, run_job, save

CS = ContentStatus
DVS = DesignedVoiceStatus


@pytest.fixture
def gemini_tts() -> FakeTtsProvider:
    return FakeTtsProvider()


@pytest.fixture
def tts_providers(gemini_tts: FakeTtsProvider) -> TtsProviders:
    return fake_tts_providers(gemini_tts)


@pytest.fixture
def designer() -> FakeVoiceDesigner:
    return FakeVoiceDesigner()


@pytest.fixture
def design_context(job_context: JobContext, designer: FakeVoiceDesigner) -> JobContext:
    return dataclasses.replace(job_context, voice_designer=designer)


@pytest.fixture(autouse=True)
def voice_design_available(api_client: AsyncClient) -> None:
    """Voice Design is available (as with a user's key) unless a test says not."""
    set_voice_design_reason(api_client, None)


def gemini_series() -> tuple[Series, Character]:
    series = make_series()
    series.tts_provider = TtsProviderName.gemini
    series.voice_name = "Kore"
    ada = add_character(series, "Ada", "Puck")
    return series, ada


async def design(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    character: Character,
    prompt: str | None = "A bright, quick voice.",
) -> dict[str, object]:
    """Queue a design, run its job, and return the new candidate."""
    job = body_of(
        await api_client.post(f"/characters/{character.id}/voice/design", json={"prompt": prompt}),
        202,
    )
    finished = await run_job(db_session, str(job["id"]), handle_design_voice, context)
    # As the runner does: the job leaves the active list once its handler returns.
    set_job_status(finished, JobStatus.running)
    set_job_status(finished, JobStatus.succeeded)
    await db_session.flush()
    candidates = body_of(await api_client.get(f"/characters/{character.id}/voice/candidates"))
    newest: dict[str, object] = candidates["candidates"][-1]
    return newest


async def designed(db_session: AsyncSession, voice_id: str) -> DesignedVoice:
    voice = await db_session.scalar(
        select(DesignedVoice)
        .where(DesignedVoice.voice_id == voice_id)
        .execution_options(populate_existing=True)
    )
    assert voice is not None
    return voice


# --- Designing a candidate ----------------------------------------------------------------


async def test_designing_creates_a_candidate_with_a_sample_and_keeps_the_voice(
    api_client: AsyncClient,
    db_session: AsyncSession,
    design_context: JobContext,
    designer: FakeVoiceDesigner,
    gemini_tts: FakeTtsProvider,
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)

    candidate = await design(api_client, db_session, design_context, ada)

    assert (candidate["voice_id"], candidate["prompt"]) == ("voice_fake1", "A bright, quick voice.")
    assert designer.prompts == ["A bright, quick voice."]
    assert gemini_tts.calls[-1]["voice"] == "voice_fake1"
    sample = await api_client.get(str(candidate["sample_url"]))
    assert (sample.status_code, sample.content) == (200, b"ID3fake-audio")
    character = body_of(await api_client.get(f"/characters/{ada.id}"))
    assert (character["voice_name"], character["voice_design_prompt"]) == ("Puck", None)
    assert (await designed(db_session, "voice_fake1")).status is DVS.candidate


async def test_a_designed_voice_records_the_key_that_made_it(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    key = make_api_key()
    db_session.add(key)
    await db_session.flush()

    candidate = await design(
        api_client, db_session, dataclasses.replace(design_context, api_key_id=key.id), ada
    )

    assert (await designed(db_session, str(candidate["voice_id"]))).api_key_id == key.id


async def test_an_omitted_prompt_is_built_from_the_character(
    api_client: AsyncClient,
    db_session: AsyncSession,
    design_context: JobContext,
    designer: FakeVoiceDesigner,
) -> None:
    series, ada = gemini_series()
    ada.personality = "Curious and brave."
    await save(db_session, series)

    await design(api_client, db_session, design_context, ada, prompt=None)

    assert designer.prompts[0].startswith("The voice of Ada. Personality: Curious and brave.")


async def test_a_character_has_at_most_three_open_candidates(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    for _ in range(3):
        await design(api_client, db_session, design_context, ada)

    fourth = await api_client.post(f"/characters/{ada.id}/voice/design", json={})

    assert fourth.status_code == 409
    assert fourth.json()["error"]["details"]["limit"] == 3


async def test_one_design_at_a_time_per_character(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)

    first = await api_client.post(f"/characters/{ada.id}/voice/design", json={})
    second = await api_client.post(f"/characters/{ada.id}/voice/design", json={})

    assert (first.status_code, second.status_code) == (202, 409)


async def test_voice_design_needs_a_configured_designer(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)

    set_voice_design_reason(api_client, "No key.")
    unconfigured = await api_client.post(f"/characters/{ada.id}/voice/design", json={})

    assert unconfigured.status_code == 409
    assert "No key." in unconfigured.json()["error"]["message"]


async def test_the_app_wide_stored_voice_limit_is_409(db_session: AsyncSession) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    db_session.add(
        DesignedVoice(owner_id=TEST_OWNER_ID, voice_id="voice_other", prompt="x", status=DVS.in_use)
    )
    await db_session.flush()
    scope, character = await get_character(db_session, ada.id, for_update=True)

    with pytest.raises(InvalidTransitionError, match="1 of 1"):
        await voice_design_service.queue_design(
            db_session,
            scope,
            character,
            prompt=None,
            designer_unavailable_reason=None,
            tts_providers=fake_tts_providers(FakeTtsProvider()),
            limits=voice_design_service.VoiceDesignLimits(
                max_stored_voices=1, candidate_max_age_days=7
            ),
        )


async def test_a_failed_sample_releases_the_new_voice(
    api_client: AsyncClient,
    db_session: AsyncSession,
    design_context: JobContext,
    gemini_tts: FakeTtsProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)

    async def failing(**_: object) -> None:
        raise ProviderPermanentError("TTS said no.")

    monkeypatch.setattr(gemini_tts, "synthesize", failing)
    job = body_of(await api_client.post(f"/characters/{ada.id}/voice/design", json={}), 202)

    with pytest.raises(ProviderPermanentError):
        await run_job(db_session, str(job["id"]), handle_design_voice, design_context)

    assert (await designed(db_session, "voice_fake1")).status is DVS.released
    listed = body_of(await api_client.get(f"/characters/{ada.id}/voice/candidates"))
    assert listed["candidates"] == []


async def test_a_rerun_after_a_crash_never_creates_a_second_voice(
    api_client: AsyncClient,
    db_session: AsyncSession,
    design_context: JobContext,
    designer: FakeVoiceDesigner,
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    job = body_of(await api_client.post(f"/characters/{ada.id}/voice/design", json={}), 202)

    await run_job(db_session, str(job["id"]), handle_design_voice, design_context)
    await run_job(db_session, str(job["id"]), handle_design_voice, design_context)

    assert designer.created == ["voice_fake1"]


async def test_nothing_is_designed_for_a_deleted_character(
    api_client: AsyncClient,
    db_session: AsyncSession,
    design_context: JobContext,
    designer: FakeVoiceDesigner,
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    job = body_of(await api_client.post(f"/characters/{ada.id}/voice/design", json={}), 202)
    job_row = await db_session.get(Job, uuid.UUID(str(job["id"])))
    assert job_row is not None
    job_row.status = JobStatus.succeeded  # let the character be deleted
    await db_session.flush()
    assert (await api_client.delete(f"/characters/{ada.id}")).status_code == 204
    job_row.status = JobStatus.running

    await run_job(db_session, str(job["id"]), handle_design_voice, design_context)

    assert designer.created == []


# --- Use this voice / Discard -------------------------------------------------------------


async def test_using_a_candidate_makes_it_the_voice_and_invalidates_its_lines(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    episode = make_episode(series, [ada], ProjectStage.voiceover)
    line = add_line(add_cartoon_scene(episode, [ada]), ada)
    await save(db_session, series, episode)
    add_line_audio(line, CS.approved)
    await db_session.flush()
    candidate = await design(api_client, db_session, design_context, ada)

    body = body_of(
        await api_client.post(f"/characters/{ada.id}/voice/candidates/{candidate['id']}/use")
    )

    assert body["character"]["voice_name"] == "voice_fake1"
    assert body["character"]["voice_design_prompt"] == "A bright, quick voice."
    assert ("line_audio", "voice_changed") in {
        (item["item_type"], item["reason"]) for item in body["invalidations"]
    }
    assert (await designed(db_session, "voice_fake1")).status is DVS.in_use
    listed = body_of(await api_client.get(f"/characters/{ada.id}/voice/candidates"))
    assert listed["candidates"] == []


async def test_a_new_voice_releases_the_designed_voice_it_replaces(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    first = await design(api_client, db_session, design_context, ada)
    await api_client.post(f"/characters/{ada.id}/voice/candidates/{first['id']}/use")
    second = await design(api_client, db_session, design_context, ada)

    await api_client.post(f"/characters/{ada.id}/voice/candidates/{second['id']}/use")
    by_hand = body_of(await api_client.patch(f"/characters/{ada.id}", json={"voice_name": "Kore"}))

    assert (await designed(db_session, "voice_fake1")).status is DVS.released
    assert (await designed(db_session, "voice_fake2")).status is DVS.released
    assert by_hand["character"]["voice_design_prompt"] is None


async def test_a_voice_shared_with_another_character_is_kept(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    bo = add_character(series, "Bo", "Puck")
    await save(db_session, series)
    candidate = await design(api_client, db_session, design_context, ada)
    await api_client.post(f"/characters/{ada.id}/voice/candidates/{candidate['id']}/use")
    await api_client.patch(f"/characters/{bo.id}", json={"voice_name": "voice_fake1"})

    await api_client.patch(f"/characters/{ada.id}", json={"voice_name": "Kore"})

    assert (await designed(db_session, "voice_fake1")).status is DVS.in_use


async def test_discard_releases_a_candidate_at_once(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    await save(db_session, series)
    candidate = await design(api_client, db_session, design_context, ada)
    url = f"/characters/{ada.id}/voice/candidates/{candidate['id']}"

    discarded = await api_client.post(f"{url}/discard")
    again = await api_client.post(f"{url}/discard")
    use = await api_client.post(f"{url}/use")

    assert (discarded.status_code, again.status_code, use.status_code) == (204, 409, 409)
    voice = await designed(db_session, "voice_fake1")
    assert voice.status is DVS.released
    assert voice.released_at is not None


async def test_a_candidate_of_another_character_is_404(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    bo = add_character(series, "Bo", "Kore")
    await save(db_session, series)
    candidate = await design(api_client, db_session, design_context, ada)

    response = await api_client.post(f"/characters/{bo.id}/voice/candidates/{candidate['id']}/use")

    assert response.status_code == 404


async def test_deleting_a_character_or_series_releases_its_voices(
    api_client: AsyncClient, db_session: AsyncSession, design_context: JobContext
) -> None:
    series, ada = gemini_series()
    bo = add_character(series, "Bo", "Kore")
    await save(db_session, series)
    used = await design(api_client, db_session, design_context, ada)
    await api_client.post(f"/characters/{ada.id}/voice/candidates/{used['id']}/use")
    await design(api_client, db_session, design_context, ada)
    await design(api_client, db_session, design_context, bo)

    assert (await api_client.delete(f"/characters/{ada.id}")).status_code == 204
    after_character = [
        (await designed(db_session, voice_id)).status
        for voice_id in ("voice_fake1", "voice_fake2", "voice_fake3")
    ]
    assert (await api_client.delete(f"/series/{series.id}")).status_code == 204

    assert after_character == [DVS.released, DVS.released, DVS.candidate]
    assert (await designed(db_session, "voice_fake3")).status is DVS.released


async def test_a_narrator_voice_change_releases_a_designed_narrator_voice(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, _ = gemini_series()
    series.voice_name = "voice_narrator"
    db_session.add(
        DesignedVoice(
            owner_id=TEST_OWNER_ID, voice_id="voice_narrator", prompt="x", status=DVS.in_use
        )
    )
    await save(db_session, series)

    body_of(await api_client.patch(f"/series/{series.id}", json={"voice_name": "Kore"}))

    assert (await designed(db_session, "voice_narrator")).status is DVS.released


async def test_voice_design_status_counts_stored_voices(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    for voice_id, status in [
        ("voice_a", DVS.candidate),
        ("voice_b", DVS.in_use),
        ("voice_c", DVS.released),
        ("voice_d", DVS.deleted),
    ]:
        db_session.add(
            DesignedVoice(owner_id=TEST_OWNER_ID, voice_id=voice_id, prompt="x", status=status)
        )
    await db_session.flush()

    body = body_of(await api_client.get("/voice-design"))

    assert body == {
        "is_available": True,
        "unavailable_reason": None,
        "unavailable_code": None,
        "stored_count": 3,
        "max_stored_voices": 200,
        "max_candidates_per_character": 3,
        "candidate_max_age_days": 7,
    }


# --- The cleanup sweep --------------------------------------------------------------------


async def _add_voices(
    sessionmaker: async_sessionmaker[AsyncSession], *voices: DesignedVoice
) -> None:
    async with sessionmaker() as session:
        session.add_all(voices)
        await session.commit()


async def _status(sessionmaker: async_sessionmaker[AsyncSession], voice_id: str) -> DesignedVoice:
    async with sessionmaker() as session:
        voice = await session.scalar(
            select(DesignedVoice).where(DesignedVoice.voice_id == voice_id)
        )
        assert voice is not None
        return voice


async def _sweep(
    sessionmaker: async_sessionmaker[AsyncSession],
    designer: FakeVoiceDesigner,
    now: datetime,
    *,
    max_attempts: int = 3,
) -> int:
    async def designer_for(
        _session: AsyncSession, _api_key_id: uuid.UUID | None
    ) -> FakeVoiceDesigner:
        return designer

    return await voice_design_service.sweep_designed_voices(
        sessionmaker,
        designer_for,
        max_attempts=max_attempts,
        candidate_max_age_days=7,
        base_delay_seconds=60,
        now=lambda: now,
    )


async def test_the_sweep_deletes_released_voices_and_only_those(
    committed_sessionmaker: async_sessionmaker[AsyncSession], designer: FakeVoiceDesigner
) -> None:
    now = datetime.now(UTC)
    await _add_voices(
        committed_sessionmaker,
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_released",
            prompt="x",
            status=DVS.released,
            released_at=now,
        ),
        DesignedVoice(
            owner_id=TEST_OWNER_ID, voice_id="voice_in_use", prompt="x", status=DVS.in_use
        ),
        DesignedVoice(
            owner_id=TEST_OWNER_ID, voice_id="voice_new", prompt="x", status=DVS.candidate
        ),
    )

    deleted = await _sweep(committed_sessionmaker, designer, now)

    assert (deleted, designer.deleted) == (1, ["voice_released"])
    voice = await _status(committed_sessionmaker, "voice_released")
    assert (voice.status, voice.deleted_at is not None) == (DVS.deleted, True)
    assert (await _status(committed_sessionmaker, "voice_in_use")).status is DVS.in_use
    assert (await _status(committed_sessionmaker, "voice_new")).status is DVS.candidate


async def test_unused_candidates_expire_after_seven_days(
    committed_sessionmaker: async_sessionmaker[AsyncSession], designer: FakeVoiceDesigner
) -> None:
    now = datetime.now(UTC)
    await _add_voices(
        committed_sessionmaker,
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_old",
            prompt="x",
            created_at=now - timedelta(days=8),
        ),
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_recent",
            prompt="x",
            created_at=now - timedelta(days=6),
        ),
    )

    await _sweep(committed_sessionmaker, designer, now)

    assert designer.deleted == ["voice_old"]
    assert (await _status(committed_sessionmaker, "voice_old")).status is DVS.deleted
    assert (await _status(committed_sessionmaker, "voice_recent")).status is DVS.candidate


async def test_failed_deletions_back_off_and_stop_after_max_attempts(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
    designer: FakeVoiceDesigner,
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = datetime.now(UTC)
    designer.delete_errors["voice_stuck"] = ProviderTransientError("Gemini HTTP 503: busy")
    await _add_voices(
        committed_sessionmaker,
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_stuck",
            prompt="x",
            status=DVS.released,
            released_at=now,
        ),
    )

    await _sweep(committed_sessionmaker, designer, now, max_attempts=2)
    too_soon = await _sweep(committed_sessionmaker, designer, now + timedelta(seconds=30))
    first = await _status(committed_sessionmaker, "voice_stuck")
    with caplog.at_level(logging.WARNING):
        await _sweep(committed_sessionmaker, designer, now + timedelta(seconds=61), max_attempts=2)
    later = await _sweep(committed_sessionmaker, designer, now + timedelta(days=1), max_attempts=2)

    assert (first.delete_attempts, first.error_message) == (1, "Gemini HTTP 503: busy")
    assert (too_soon, later) == (0, 0)
    final = await _status(committed_sessionmaker, "voice_stuck")
    assert (final.status, final.delete_attempts) == (DVS.released, 2)
    assert "could not be deleted after 2 attempts" in caplog.text


async def test_a_released_voice_used_again_is_kept(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, ada = gemini_series()
    db_session.add(
        DesignedVoice(
            owner_id=TEST_OWNER_ID, voice_id="voice_back", prompt="x", status=DVS.released
        )
    )
    await save(db_session, series)

    await api_client.patch(f"/characters/{ada.id}", json={"voice_name": "voice_back"})

    voice = await designed(db_session, "voice_back")
    assert (voice.status, voice.released_at) == (DVS.in_use, None)


def test_storage_path_of_a_sample_is_per_series(storage: LocalStorage) -> None:
    series_id, voice_id = uuid.uuid4(), uuid.uuid4()
    path = designed_voice_sample_path(series_id, voice_id)
    assert path == f"series/{series_id}/voices/{voice_id}.mp3"
    assert storage.resolve(path).is_relative_to(storage.resolve("series"))
