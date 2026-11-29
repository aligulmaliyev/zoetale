"""API tests for persisted voice replacement notices (list per owner, dismiss)."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import VoiceReplacementReason
from app.services.voice_replacements import record_voice_replacement
from tests.factories import TEST_OWNER_ID, add_character, make_project, make_series
from tests.integration.series_support import body_of, save


async def test_notices_are_listed_per_owner_until_dismissed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Achernar")
    project = make_project()
    await save(db_session, series, project)
    narrator = record_voice_replacement(
        db_session,
        reason=VoiceReplacementReason.edge_tts_removed,
        owner_id=TEST_OWNER_ID,
        series_id=series.id,
        previous_voice="en-US-AriaNeural",
        new_voice="Kore",
    )
    character = record_voice_replacement(
        db_session,
        reason=VoiceReplacementReason.edge_tts_removed,
        owner_id=TEST_OWNER_ID,
        series_id=series.id,
        character_id=ada.id,
        character_name="Ada",
        previous_voice="en-US-GuyNeural",
        new_voice="Achernar",
    )
    record_voice_replacement(
        db_session,
        reason=VoiceReplacementReason.edge_tts_removed,
        owner_id=TEST_OWNER_ID,
        project_id=project.id,
        previous_voice="en-US-AriaNeural",
        new_voice="Kore",
    )
    await db_session.flush()

    listed = body_of(
        await api_client.get("/voice-replacements", params={"series_id": str(series.id)})
    )
    dismissed = await api_client.post(f"/voice-replacements/{narrator.id}/dismiss")
    again = await api_client.post(f"/voice-replacements/{narrator.id}/dismiss")
    after = body_of(
        await api_client.get("/voice-replacements", params={"series_id": str(series.id)})
    )
    of_project = body_of(
        await api_client.get("/voice-replacements", params={"project_id": str(project.id)})
    )

    assert [item["id"] for item in listed["replacements"]] == [str(narrator.id), str(character.id)]
    assert listed["replacements"][1] | {"id": None, "created_at": None} == {
        "id": None,
        "series_id": str(series.id),
        "project_id": None,
        "character_id": str(ada.id),
        "character_name": "Ada",
        "previous_voice": "en-US-GuyNeural",
        "new_voice": "Achernar",
        "reason": "edge_tts_removed",
        "created_at": None,
    }
    assert (dismissed.status_code, again.status_code) == (204, 204)
    assert [item["id"] for item in after["replacements"]] == [str(character.id)]
    assert [item["new_voice"] for item in of_project["replacements"]] == ["Kore"]


async def test_listing_needs_exactly_one_owner(api_client: AsyncClient) -> None:
    neither = await api_client.get("/voice-replacements")
    both = await api_client.get(
        "/voice-replacements",
        params={"series_id": str(uuid.uuid4()), "project_id": str(uuid.uuid4())},
    )

    assert (neither.status_code, both.status_code) == (422, 422)


async def test_dismissing_an_unknown_notice_is_404(api_client: AsyncClient) -> None:
    response = await api_client.post(f"/voice-replacements/{uuid.uuid4()}/dismiss")

    assert response.status_code == 404
