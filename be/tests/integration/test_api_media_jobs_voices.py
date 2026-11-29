"""API tests for /jobs, /assets/.../file (with HTTP Range), and /voices."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.project import Project
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, audio_path, render_path, subtitle_path
from tests.factories import add_audio, add_render, add_scene, make_project
from tests.fakes.providers import GEMINI_UNAVAILABLE_REASON, fake_tts_providers

MISSING_ID = uuid.uuid4()
VIDEO_BYTES = bytes(range(256)) * 4


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


async def test_read_job(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, make_project())
    queued = (await api_client.post(f"/projects/{project.id}/script/generate")).json()

    response = await api_client.get(f"/jobs/{queued['id']}")

    assert response.status_code == 200
    assert response.json() == queued


async def test_read_missing_job_is_404(api_client: AsyncClient) -> None:
    response = await api_client.get(f"/jobs/{MISSING_ID}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def _project_with_render(
    db_session: AsyncSession, storage: LocalStorage, *, version: int = 1
) -> Project:
    project = await _save(db_session, make_project(ProjectStage.render))
    render = add_render(project, ContentStatus.pending_approval, version=version)
    relative_path = render_path(project.id, version)
    await storage.write_bytes(relative_path, VIDEO_BYTES)
    render.file_path = relative_path
    await db_session.flush()
    return project


async def test_project_read_includes_versioned_media_url(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage, version=3)
    render = project.current_render
    assert render is not None

    body = (await api_client.get(f"/projects/{project.id}")).json()

    assert body["current_render"]["file_url"] == f"/assets/renders/{render.id}/file?v=3"


async def test_stream_whole_file(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage)
    render = project.current_render
    assert render is not None

    response = await api_client.get(f"/assets/renders/{render.id}/file", params={"v": 1})

    assert response.status_code == 200
    assert response.content == VIDEO_BYTES
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    assert "immutable" in response.headers["cache-control"]


async def test_stream_byte_range(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage)
    render = project.current_render
    assert render is not None

    response = await api_client.get(
        f"/assets/renders/{render.id}/file", headers={"Range": "bytes=100-199"}
    )

    assert response.status_code == 206
    assert response.content == VIDEO_BYTES[100:200]
    assert response.headers["content-range"] == f"bytes 100-199/{len(VIDEO_BYTES)}"


async def test_stream_unsatisfiable_range_is_416(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage)
    render = project.current_render
    assert render is not None

    response = await api_client.get(
        f"/assets/renders/{render.id}/file", headers={"Range": "bytes=5000-6000"}
    )

    assert response.status_code == 416


async def test_stream_audio_and_its_subtitles(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    audio = add_audio(scene, ContentStatus.pending_approval)
    await _save(db_session, project)
    audio.file_path = audio_path(project.id, scene.id, 1)
    audio.subtitle_path = subtitle_path(project.id, scene.id, 1)
    await storage.write_bytes(audio.file_path, b"ID3audio")
    await storage.write_text(audio.subtitle_path, "1\n00:00:00,000 --> 00:00:01,000\nHi\n")
    await db_session.flush()

    body = (await api_client.get(f"/projects/{project.id}")).json()
    urls = body["scenes"][0]["current_audio"]
    media = await api_client.get(urls["file_url"])
    subtitles = await api_client.get(urls["subtitle_url"])

    assert media.status_code == 200 and media.content == b"ID3audio"
    assert media.headers["content-type"] == "audio/mpeg"
    assert subtitles.status_code == 200 and "Hi" in subtitles.text
    assert urls["subtitle_url"].endswith("?v=1&kind=subtitle")


async def test_stream_asset_without_file_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project(ProjectStage.render))
    render = add_render(project, ContentStatus.generating)
    await db_session.flush()

    response = await api_client.get(f"/assets/renders/{render.id}/file")

    assert response.status_code == 404


async def test_stream_subtitles_of_an_image_is_404(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage)
    render = project.current_render
    assert render is not None

    response = await api_client.get(
        f"/assets/renders/{render.id}/file", params={"kind": "subtitle"}
    )

    assert response.status_code == 404


async def test_stream_missing_asset_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.get(f"/assets/images/{MISSING_ID}/file")).status_code == 404


async def test_stream_unknown_asset_type_is_422(api_client: AsyncClient) -> None:
    assert (await api_client.get(f"/assets/videos/{MISSING_ID}/file")).status_code == 422


async def test_list_voices_is_the_same_for_every_language(api_client: AsyncClient) -> None:
    azerbaijani = await api_client.get("/voices", params={"language": "az-AZ"})
    every = await api_client.get("/voices")

    assert azerbaijani.status_code == 200
    assert azerbaijani.json() == {
        "provider": "gemini",
        "voices": [
            {
                "short_name": "Kore",
                "locale": "multilingual",
                "gender": None,
                "friendly_name": "Kore (Firm)",
                "description": "Firm",
                "sample_url": None,
            },
            {
                "short_name": "Puck",
                "locale": "multilingual",
                "gender": None,
                "friendly_name": "Puck (Upbeat)",
                "description": "Upbeat",
                "sample_url": None,
            },
        ],
    }
    assert every.json() == azerbaijani.json()


class TestWithGeminiUnavailable:
    @pytest.fixture
    def tts_providers(self) -> TtsProviders:
        return fake_tts_providers(unavailable_reason=GEMINI_UNAVAILABLE_REASON)

    async def test_list_voices_is_409(self, api_client: AsyncClient) -> None:
        response = await api_client.get("/voices")

        assert response.status_code == 409
        assert "GEMINI_API_KEY" in response.json()["error"]["message"]


async def test_download_render_is_an_attachment_named_after_the_project(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage, version=2)
    project.title = 'Bakı "gecə"\r\nX-Evil: 1'
    await db_session.flush()
    render = project.current_render
    assert render is not None

    response = await api_client.get(
        f"/assets/renders/{render.id}/file", params={"v": 2, "download": "true"}
    )

    assert response.status_code == 200
    assert response.content == VIDEO_BYTES
    disposition = response.headers["content-disposition"]
    assert disposition == ("attachment; filename*=utf-8''Bak%C4%B1-gec%C9%99-X-Evil-1-v2.mp4")
    assert "x-evil" not in response.headers


async def test_streaming_is_not_an_attachment(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _project_with_render(db_session, storage)
    render = project.current_render
    assert render is not None

    response = await api_client.get(f"/assets/renders/{render.id}/file", params={"v": 1})

    assert "content-disposition" not in response.headers
