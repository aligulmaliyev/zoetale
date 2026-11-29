"""API tests for the project's TTS provider (Gemini only), voices, and narration style."""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.services.voice_service import TtsProviders
from tests.factories import add_audio, add_image, add_scene, details_of, make_project
from tests.fakes.providers import GEMINI_UNAVAILABLE_REASON, fake_tts_providers

NEW_PROJECT = {
    "title": "Volcanoes",
    "topic": "How volcanoes work",
    "language": "en-US",
    "voice_name": "Kore",
    "aspect_ratio": "16:9",
    "target_duration_seconds": 30,
    "style_prompt": "watercolor",
}


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


def _voiced_project() -> Project:
    """A voiceover-stage project with one scene: approved image and approved audio."""
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved)
    add_audio(scene, ContentStatus.approved)
    return project


async def _job_count(db_session: AsyncSession) -> int:
    return (await db_session.execute(select(func.count()).select_from(Job))).scalar_one()


async def test_new_project_uses_gemini_and_keeps_its_narration_style(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post(
        "/projects", json={**NEW_PROJECT, "narration_style": "calm, medium pace"}
    )

    assert response.status_code == 201
    assert response.json()["tts_provider"] == "gemini"
    assert response.json()["narration_style"] == "calm, medium pace"


async def test_new_project_with_a_voice_that_is_not_a_gemini_voice_is_422(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post(
        "/projects", json={**NEW_PROJECT, "voice_name": "en-US-AriaNeural"}
    )

    assert response.status_code == 422
    assert details_of(response) == {
        "tts_provider": "gemini",
        "voice_name": "en-US-AriaNeural",
    }


@pytest.mark.parametrize("path", ["/projects", "/series"])
async def test_edge_is_not_a_provider_any_more(api_client: AsyncClient, path: str) -> None:
    response = await api_client.post(path, json={**NEW_PROJECT, "tts_provider": "edge"})

    assert response.status_code == 422


async def test_narration_style_change_makes_existing_audio_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiced_project())

    response = await api_client.patch(
        f"/projects/{project.id}", json={"narration_style": "whispered"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["narration_style"] == "whispered"
    audio = body["scenes"][0]["current_audio"]
    assert audio["status"] == "draft"
    assert {
        "item_type": "audio",
        "item_id": audio["id"],
        "reason": "voice_changed",
        "project_id": None,
        "details": None,
    } in body["invalidations"]
    assert body["stage"] == "voiceover"


async def test_narration_style_too_long_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())

    response = await api_client.patch(
        f"/projects/{project.id}", json={"narration_style": "x" * 501}
    )

    assert response.status_code == 422


async def test_voice_change_makes_existing_audio_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiced_project())

    response = await api_client.patch(f"/projects/{project.id}", json={"voice_name": "Puck"})

    assert response.status_code == 200
    body = response.json()
    assert (body["tts_provider"], body["voice_name"]) == ("gemini", "Puck")
    assert body["scenes"][0]["current_audio"]["status"] == "draft"


async def test_voice_change_to_an_unknown_voice_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiced_project())

    response = await api_client.patch(f"/projects/{project.id}", json={"voice_name": "Nobody"})

    assert response.status_code == 422


async def test_voices_and_providers_list_gemini_only(api_client: AsyncClient) -> None:
    voices = await api_client.get("/voices", params={"provider": "gemini"})
    providers = await api_client.get("/tts-providers")

    assert voices.status_code == 200
    assert voices.json()["provider"] == "gemini"
    assert [voice["short_name"] for voice in voices.json()["voices"]] == ["Kore", "Puck"]
    assert voices.json()["voices"][0]["description"] == "Firm"
    assert providers.json()["providers"] == [
        {
            "name": "gemini",
            "is_available": True,
            "unavailable_reason": None,
            "unavailable_code": None,
            "is_default": True,
            "is_platform": False,
        },
        # M28: listed even where this server has not set it up.
        {
            "name": "elevenlabs",
            "is_available": False,
            "unavailable_reason": "Not configured.",
            "unavailable_code": None,
            "is_default": False,
            "is_platform": True,
        },
    ]


async def test_audio_is_queued(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, _voiced_project())

    response = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 202


class TestWithGeminiUnavailable:
    @pytest.fixture
    def tts_providers(self) -> TtsProviders:
        return fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON)

    async def test_new_project_is_422_with_the_reason(self, api_client: AsyncClient) -> None:
        response = await api_client.post("/projects", json=NEW_PROJECT)

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_input"
        assert response.json()["error"]["details"]["reason"] == GEMINI_UNAVAILABLE_REASON

    async def test_audio_is_409_and_queues_nothing(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        project = await _save(db_session, _voiced_project())
        scene = project.scenes[0]

        generate = await api_client.post(
            f"/projects/{project.id}/audio/generate", json={"include_existing": True}
        )
        regenerate = await api_client.post(f"/scenes/{scene.id}/audio/regenerate")

        for response in (generate, regenerate):
            assert response.status_code == 409
            assert details_of(response) == {
                "tts_provider": "gemini",
                "reason": GEMINI_UNAVAILABLE_REASON,
            }
        assert await _job_count(db_session) == 0

    async def test_providers_report_the_reason(self, api_client: AsyncClient) -> None:
        providers = await api_client.get("/tts-providers")

        assert providers.json()["providers"][0] == {
            "name": "gemini",
            "is_available": False,
            "unavailable_reason": GEMINI_UNAVAILABLE_REASON,
            "unavailable_code": None,
            "is_default": True,
            "is_platform": False,
        }
