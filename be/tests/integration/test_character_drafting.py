"""Characters from a name and voice suggestions with samples (M16). Only fakes: no call
ever reaches Google."""

import dataclasses
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    ContentStatus,
    DesignedVoiceStatus,
    JobStatus,
    JobType,
    ProjectStage,
    VoiceSuggestionStatus,
)
from app.db.models.character import Character
from app.db.models.designed_voice import DesignedVoice
from app.db.models.job import Job
from app.db.models.series import Series
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import ProviderPermanentError
from app.providers.base import MAX_CHARACTERS_PER_SERIES, SynthesizedAudio
from app.providers.gemini_voices import PREBUILT_VOICES
from app.services.state_machine import set_job_status
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.workers.handlers import (
    JobContext,
    handle_design_voice,
    handle_draft_character,
    handle_suggest_voices,
)
from tests.conftest import set_voice_design_reason
from tests.factories import TEST_OWNER_ID, add_character, make_completed_episode, make_series
from tests.fakes.providers import (
    FakeTextProvider,
    FakeTtsProvider,
    FakeVoiceDesigner,
    fake_tts_providers,
    gemini_voice,
)
from tests.integration.series_support import body_of, run_job, save

VS = VoiceSuggestionStatus


@pytest.fixture
def gemini_tts() -> FakeTtsProvider:
    """Speaks every prebuilt voice, like the real engine."""
    return FakeTtsProvider(
        voices=[gemini_voice(name, text) for name, text in PREBUILT_VOICES.items()]
    )


@pytest.fixture
def tts_providers(gemini_tts: FakeTtsProvider) -> TtsProviders:
    return fake_tts_providers(gemini_tts)


@pytest.fixture
def designer() -> FakeVoiceDesigner:
    return FakeVoiceDesigner()


@pytest.fixture
def text_provider() -> FakeTextProvider:
    return FakeTextProvider()


@pytest.fixture
def context(
    job_context: JobContext, designer: FakeVoiceDesigner, text_provider: FakeTextProvider
) -> JobContext:
    return dataclasses.replace(job_context, voice_designer=designer, text_provider=text_provider)


@pytest.fixture(autouse=True)
def voice_design_available(api_client: AsyncClient) -> None:
    """Voice Design is available (as with a user's key) unless a test says not."""
    set_voice_design_reason(api_client, None)


def a_series() -> tuple[Series, Character]:
    """The narrator speaks with Kore, Ada with Achernar."""
    series = make_series()
    series.language = "az-AZ"
    series.voice_name = "Kore"
    ada = add_character(series, "Ada", "Achernar")
    ada.voice_style = "soft"
    return series, ada


async def finish(db_session: AsyncSession, job: Job) -> None:
    """As the runner does after the handler returned."""
    set_job_status(job, JobStatus.running)
    set_job_status(job, JobStatus.succeeded)
    await db_session.flush()


async def suggest(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    character: Character,
    **body: Any,
) -> list[dict[str, Any]]:
    """Queue suggestions, run the job, and return the open suggestions."""
    queued = body_of(
        await api_client.post(f"/characters/{character.id}/voice/suggest", json=body), 202
    )
    job = await run_job(db_session, str(queued["id"]), handle_suggest_voices, context)
    await finish(db_session, job)
    listed = body_of(await api_client.get(f"/characters/{character.id}/voice/suggestions"))
    suggestions: list[dict[str, Any]] = listed["suggestions"]
    return suggestions


async def design_round_candidate(db_session: AsyncSession, context: JobContext) -> None:
    """Run the design job a suggestion round queued (the only design job)."""
    design = await db_session.scalar(select(Job).where(Job.job_type == JobType.design_voice))
    assert design is not None
    await run_job(db_session, str(design.id), handle_design_voice, context)
    await finish(db_session, design)


async def designed(db_session: AsyncSession, voice_id: str) -> DesignedVoice:
    voice = await db_session.scalar(
        select(DesignedVoice)
        .where(DesignedVoice.voice_id == voice_id)
        .execution_options(populate_existing=True)
    )
    assert voice is not None
    return voice


async def rows(db_session: AsyncSession, character_id: uuid.UUID) -> list[VoiceSuggestion]:
    return list(
        await db_session.scalars(
            select(VoiceSuggestion)
            .where(VoiceSuggestion.character_id == character_id)
            .order_by(VoiceSuggestion.created_at, VoiceSuggestion.rank)
            .execution_options(populate_existing=True)
        )
    )


# --- Character from a name -----------------------------------------------------------------


async def test_a_draft_is_the_job_result_and_creates_nothing(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    text_provider: FakeTextProvider,
) -> None:
    series, _ = a_series()
    series.world_description = "A village by the sea."
    await save(db_session, series)

    queued = body_of(
        await api_client.post(
            f"/series/{series.id}/characters/draft", json={"phrase": "  qara   quzu "}
        ),
        202,
    )
    job = await run_job(db_session, str(queued["id"]), handle_draft_character, context)
    await finish(db_session, job)
    read = body_of(await api_client.get(f"/jobs/{job.id}"))

    assert queued["job_type"] == "draft_character"
    assert read["character_draft"] == {
        "name": "Qara quzu",
        "personality": "Qara quzu is brave.",
        "visual_description": "A small cartoon qara quzu.",
        "voice_style": "bright",
    }
    assert text_provider.calls[-1] | {"format": None} == {
        "format": None,
        "phrase": "qara quzu",
        "language": "az-AZ",
        "world_description": "A village by the sea.",
        "tone": "warm, funny",
        "target_audience": "children 4-7",
        "style_prompt": "watercolor",
        "existing": ["Ada"],
    }
    series_body = body_of(await api_client.get(f"/series/{series.id}"))
    assert [character["name"] for character in series_body["characters"]] == ["Ada"]


async def test_a_saved_draft_is_a_normal_character(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, _ = a_series()
    await save(db_session, series)
    queued = body_of(
        await api_client.post(f"/series/{series.id}/characters/draft", json={"phrase": "quzu"}),
        202,
    )
    job = await run_job(db_session, str(queued["id"]), handle_draft_character, context)
    await finish(db_session, job)
    draft = body_of(await api_client.get(f"/jobs/{job.id}"))["character_draft"]

    created = body_of(
        await api_client.post(
            f"/series/{series.id}/characters", json={**draft, "personality": "Edited."}
        ),
        201,
    )

    assert (created["name"], created["personality"]) == ("Quzu", "Edited.")
    assert created["voice_style"] == "bright"


async def test_other_jobs_have_no_draft(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)

    queued = body_of(await api_client.post(f"/characters/{ada.id}/voice/suggest", json={}), 202)

    assert (queued["result"], queued["character_draft"]) == (None, None)


@pytest.mark.parametrize("phrase", ["", "x" * 101])
async def test_the_phrase_is_one_to_100_characters(
    api_client: AsyncClient, db_session: AsyncSession, phrase: str
) -> None:
    series, _ = a_series()
    await save(db_session, series)

    response = await api_client.post(
        f"/series/{series.id}/characters/draft", json={"phrase": phrase}
    )

    assert response.status_code == 422


async def test_a_full_series_cannot_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, _ = a_series()
    for index in range(MAX_CHARACTERS_PER_SERIES - 1):
        add_character(series, f"Extra {index}", "Puck")
    await save(db_session, series)

    response = await api_client.post(
        f"/series/{series.id}/characters/draft", json={"phrase": "quzu"}
    )

    assert response.status_code == 409


# --- Voice suggestions ------------------------------------------------------------------------


async def test_suggestions_prefer_unused_voices_and_each_speaks_the_same_line(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    gemini_tts: FakeTtsProvider,
    text_provider: FakeTextProvider,
) -> None:
    series, ada = a_series()
    add_character(series, "Max", "Achird")
    await save(db_session, series)

    suggestions = await suggest(api_client, db_session, context, ada)

    # Achernar (Ada's own) is free for her; Achird (Max) and Kore (narrator) are used.
    assert text_provider.calls[-1]["used"] == ["Achird", "Kore"]
    assert [(item["rank"], item["voice_name"]) for item in suggestions] == [
        (1, "Achernar"),
        (2, "Algenib"),
        (3, "Algieba"),
    ]
    assert {item["sample_text"] for item in suggestions} == {"I am Ada."}
    assert suggestions[0]["reason"] == "Fits Ada."
    assert [(call["text"], call["voice"], call["style"]) for call in gemini_tts.calls] == [
        ("I am Ada.", "Achernar", "soft"),
        ("I am Ada.", "Algenib", "soft"),
        ("I am Ada.", "Algieba", "soft"),
    ]
    sample = await api_client.get(suggestions[1]["sample_url"])
    assert (sample.status_code, sample.content) == (200, b"ID3fake-audio")


async def test_a_new_request_discards_the_open_suggestions_and_their_samples(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    storage: LocalStorage,
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    first = await suggest(api_client, db_session, context, ada)
    old_rows = await rows(db_session, ada.id)

    second = await suggest(api_client, db_session, context, ada)

    assert {item["id"] for item in first}.isdisjoint({item["id"] for item in second})
    first_ids = {item["id"] for item in first}
    assert {row.status for row in await rows(db_session, ada.id) if str(row.id) in first_ids} == {
        VS.discarded
    }
    assert not any(storage.resolve(row.sample_path).exists() for row in old_rows)
    old_sample = await api_client.get(first[0]["sample_url"])
    assert old_sample.status_code == 404


async def test_one_suggestion_job_at_a_time_per_character(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, ada = a_series()
    await save(db_session, series)

    first = await api_client.post(f"/characters/{ada.id}/voice/suggest", json={})
    second = await api_client.post(f"/characters/{ada.id}/voice/suggest", json={})

    assert (first.status_code, second.status_code) == (202, 409)


async def test_a_rerun_saves_nothing_twice(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    queued = body_of(await api_client.post(f"/characters/{ada.id}/voice/suggest", json={}), 202)

    job = await run_job(db_session, str(queued["id"]), handle_suggest_voices, context)
    await run_job(db_session, str(job.id), handle_suggest_voices, context)

    assert len(await rows(db_session, ada.id)) == 3


async def test_a_failed_sample_fails_the_job_and_keeps_nothing(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    gemini_tts: FakeTtsProvider,
    storage: LocalStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    queued = body_of(await api_client.post(f"/characters/{ada.id}/voice/suggest", json={}), 202)
    spoken: list[str] = []

    async def fail_on_third(*, text: str, voice: str, style: str | None = None) -> SynthesizedAudio:
        spoken.append(voice)
        if len(spoken) == 3:
            raise ProviderPermanentError("TTS is down.")
        return SynthesizedAudio(audio_mp3=b"ID3", subtitles_srt="")

    monkeypatch.setattr(gemini_tts, "synthesize", fail_on_third)

    with pytest.raises(ProviderPermanentError):
        await run_job(db_session, str(queued["id"]), handle_suggest_voices, context)

    assert await rows(db_session, ada.id) == []
    folder = storage.resolve(f"series/{series.id}/characters/{ada.id}/suggestions")
    assert not folder.exists() or not any(folder.iterdir())


async def test_a_deleted_character_gets_no_suggestions(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    queued = body_of(await api_client.post(f"/characters/{ada.id}/voice/suggest", json={}), 202)
    assert (await api_client.delete(f"/characters/{ada.id}")).status_code == 204

    await run_job(db_session, str(queued["id"]), handle_suggest_voices, context)

    assert await db_session.scalar(select(VoiceSuggestion)) is None


class TestWithoutGeminiTts:
    @pytest.fixture
    def tts_providers(self) -> TtsProviders:
        return fake_tts_providers(unavailable_reason="GEMINI_API_KEY is not set.")

    async def test_suggestions_are_409(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        series, ada = a_series()
        await save(db_session, series)

        response = await api_client.post(f"/characters/{ada.id}/voice/suggest", json={})

        assert response.status_code == 409
        assert response.json()["error"]["details"]["tts_provider"] == "gemini"


# --- Picking a voice -------------------------------------------------------------------------


async def test_using_a_suggestion_changes_the_voice_and_closes_the_others(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    storage: LocalStorage,
) -> None:
    series, episode, ada, _ = make_completed_episode()
    episode.stage = ProjectStage.voiceover
    ada.voice_design_prompt = "An old prompt."
    await save(db_session, series, episode)
    # Designed separately with "Design a voice": not part of the suggestion round.
    db_session.add(
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_open",
            prompt="x",
            character_id=ada.id,
            series_id=series.id,
        )
    )
    await db_session.flush()
    suggestions = await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    await design_round_candidate(db_session, context)
    picked = suggestions[1]

    body = body_of(
        await api_client.post(f"/characters/{ada.id}/voice/suggestions/{picked['id']}/use")
    )

    assert (body["character"]["voice_name"], body["character"]["voice_design_prompt"]) == (
        picked["voice_name"],
        None,
    )
    ada_lines = [
        line.current_audio.id  # type: ignore[union-attr]
        for scene in episode.scenes
        for line in scene.lines
        if line.character_id == ada.id
    ]
    assert {
        item["item_id"] for item in body["invalidations"] if item["reason"] == "voice_changed"
    } == {str(item) for item in ada_lines}
    statuses = {row.voice_name: row.status for row in await rows(db_session, ada.id)}
    assert statuses[picked["voice_name"]] is VS.used
    assert sorted(status.value for status in statuses.values()) == [
        "discarded",
        "discarded",
        "used",
    ]
    others = [item for item in suggestions if item["id"] != picked["id"]]
    assert [(await api_client.get(item["sample_url"])).status_code for item in others] == [
        404
    ] * len(others)
    assert (await designed(db_session, "voice_open")).status is DesignedVoiceStatus.candidate
    assert (await designed(db_session, "voice_fake1")).status is DesignedVoiceStatus.released
    assert body_of(await api_client.get(f"/characters/{ada.id}/voice/suggestions")) == {
        "suggestions": []
    }


async def test_a_closed_or_foreign_suggestion_cannot_be_used(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    max_ = add_character(series, "Max", "Achird")
    await save(db_session, series)
    first = await suggest(api_client, db_session, context, ada)
    await suggest(api_client, db_session, context, ada)

    closed = await api_client.post(f"/characters/{ada.id}/voice/suggestions/{first[0]['id']}/use")
    foreign = await api_client.post(f"/characters/{max_.id}/voice/suggestions/{first[0]['id']}/use")

    assert (closed.status_code, foreign.status_code) == (409, 404)


async def test_using_the_rounds_candidate_discards_its_suggestions_only(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    suggestions = await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    await design_round_candidate(db_session, context)
    db_session.add(
        DesignedVoice(
            owner_id=TEST_OWNER_ID,
            voice_id="voice_other",
            prompt="x",
            character_id=ada.id,
            series_id=series.id,
        )
    )
    await db_session.flush()
    round_candidate = await designed(db_session, "voice_fake1")

    used = await api_client.post(f"/characters/{ada.id}/voice/candidates/{round_candidate.id}/use")

    assert used.status_code == 200
    assert {row.status for row in await rows(db_session, ada.id)} == {VS.discarded}
    samples = [(await api_client.get(item["sample_url"])).status_code for item in suggestions]
    assert samples == [404] * len(suggestions)
    assert (await designed(db_session, "voice_fake1")).status is DesignedVoiceStatus.in_use
    assert (await designed(db_session, "voice_other")).status is DesignedVoiceStatus.candidate


async def test_using_a_separate_candidate_closes_the_round_and_keeps_other_candidates(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    for voice_id in ("voice_mine", "voice_spare"):
        db_session.add(
            DesignedVoice(
                owner_id=TEST_OWNER_ID,
                voice_id=voice_id,
                prompt="x",
                character_id=ada.id,
                series_id=series.id,
                sample_path="series/x.mp3",
            )
        )
    await db_session.flush()
    await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    await design_round_candidate(db_session, context)
    mine = await designed(db_session, "voice_mine")

    used = await api_client.post(f"/characters/{ada.id}/voice/candidates/{mine.id}/use")

    assert used.status_code == 200
    assert {row.status for row in await rows(db_session, ada.id)} == {VS.discarded}
    assert (await designed(db_session, "voice_fake1")).status is DesignedVoiceStatus.released
    assert (await designed(db_session, "voice_spare")).status is DesignedVoiceStatus.candidate


async def test_a_round_candidate_finished_after_a_pick_is_released(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    suggestions = await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    picked = suggestions[0]
    assert (
        await api_client.post(f"/characters/{ada.id}/voice/suggestions/{picked['id']}/use")
    ).status_code == 200

    await design_round_candidate(db_session, context)

    assert (await designed(db_session, "voice_fake1")).status is DesignedVoiceStatus.released


async def test_a_new_round_keeps_the_previous_rounds_candidate(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    await design_round_candidate(db_session, context)

    await suggest(api_client, db_session, context, ada)

    assert (await designed(db_session, "voice_fake1")).status is DesignedVoiceStatus.candidate


# --- A Voice Design candidate as a fourth option ---------------------------------------------


async def test_a_designed_candidate_speaks_the_same_line(
    api_client: AsyncClient,
    db_session: AsyncSession,
    context: JobContext,
    designer: FakeVoiceDesigner,
    gemini_tts: FakeTtsProvider,
) -> None:
    series, ada = a_series()
    ada.personality = "Shy."
    await save(db_session, series)

    await suggest(api_client, db_session, context, ada, include_designed_voice=True)
    suggest_job = await db_session.scalar(select(Job).where(Job.job_type == JobType.suggest_voices))
    design = await db_session.scalar(select(Job).where(Job.job_type == JobType.design_voice))
    assert suggest_job is not None and design is not None
    await run_job(db_session, str(design.id), handle_design_voice, context)

    assert suggest_job.result == {"design_job_id": str(design.id)}
    assert design.payload["sample_text"] == "I am Ada."
    assert gemini_tts.calls[-1] | {"style": None} == {
        "text": "I am Ada.",
        "voice": "voice_fake1",
        "style": None,
    }
    assert designer.prompts[0].startswith("The voice of Ada. Personality: Shy.")


async def test_without_voice_design_asking_for_a_candidate_is_409(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    set_voice_design_reason(api_client, "No key.")

    with_design = await api_client.post(
        f"/characters/{ada.id}/voice/suggest", json={"include_designed_voice": True}
    )
    without = await api_client.post(f"/characters/{ada.id}/voice/suggest", json={})

    assert (with_design.status_code, without.status_code) == (409, 202)


async def test_a_candidate_that_cannot_be_made_any_more_is_skipped_with_the_reason(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    series, ada = a_series()
    await save(db_session, series)
    queued = body_of(
        await api_client.post(
            f"/characters/{ada.id}/voice/suggest", json={"include_designed_voice": True}
        ),
        202,
    )
    for index in range(3):
        db_session.add(
            DesignedVoice(
                owner_id=TEST_OWNER_ID,
                voice_id=f"voice_waiting{index}",
                prompt="x",
                character_id=ada.id,
                series_id=series.id,
            )
        )
    await db_session.flush()

    job = await run_job(db_session, str(queued["id"]), handle_suggest_voices, context)

    assert (
        job.result is not None
        and "3 designed voices waiting" in job.result["designed_voice_skipped"]
    )
    assert len(await rows(db_session, ada.id)) == 3
    assert await db_session.scalar(select(Job).where(Job.job_type == JobType.design_voice)) is None


async def test_a_suggestion_job_left_line_audio_untouched(
    api_client: AsyncClient, db_session: AsyncSession, context: JobContext
) -> None:
    """Suggesting never changes the voice: only "use" does."""
    series, episode, ada, _ = make_completed_episode()
    episode.stage = ProjectStage.voiceover
    await save(db_session, series, episode)

    await suggest(api_client, db_session, context, ada)

    statuses = {
        line.current_audio.status  # type: ignore[union-attr]
        for scene in episode.scenes
        for line in scene.lines
    }
    assert statuses == {ContentStatus.approved}
    assert body_of(await api_client.get(f"/characters/{ada.id}"))["voice_name"] == "Kore"
