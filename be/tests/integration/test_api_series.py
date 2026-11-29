"""API tests for series: standards, style reference image uploads, change propagation to
episodes in progress (voices), and deletion."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.storage.local import LocalStorage
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_line,
    details_of,
    make_completed_episode,
    make_episode,
    make_series,
)
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, save, write_design_files

CS = ContentStatus
NEW_SERIES = {
    "title": "Mira and Bolt",
    "world_description": "A seaside town with a lighthouse.",
    "tone": "warm, funny",
    "target_audience": "children 4-7",
    "language": "en-US",
    "aspect_ratio": "16:9",
    "style_prompt": "soft watercolor",
    "voice_name": "Kore",
    "target_episode_duration_seconds": 60,
}
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 24
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _upload(data: bytes, name: str = "style.png", content_type: str = "image/png") -> Any:
    return {"file": (name, data, content_type)}


def _reasons(body: dict[str, Any]) -> set[tuple[str, str]]:
    return {(item["item_type"], item["reason"]) for item in body["invalidations"]}


# --- Standards ----------------------------------------------------------------------------


async def test_create_read_and_list_a_series(api_client: AsyncClient) -> None:
    body = body_of(await api_client.post("/series", json=NEW_SERIES), 201)

    assert body["world_description"] == "A seaside town with a lighthouse."
    assert (body["tts_provider"], body["is_subtitles_enabled"]) == ("gemini", False)
    assert (body["characters"], body["style_images"]) == ([], [])
    assert body_of(await api_client.get(f"/series/{body['id']}"))["title"] == "Mira and Bolt"
    listed = body_of(await api_client.get("/series"))["series"]
    assert [item["id"] for item in listed] == [body["id"]]


async def test_series_voice_must_belong_to_its_provider(api_client: AsyncClient) -> None:
    response = await api_client.post(
        "/series", json={**NEW_SERIES, "voice_name": "en-US-AriaNeural"}
    )

    assert response.status_code == 422


async def test_language_and_aspect_ratio_lock_once_designs_exist(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    empty = make_series()
    designed = make_series()
    add_character(designed, "Ada")
    await save(db_session, empty, designed)

    changed = await api_client.patch(f"/series/{empty.id}", json={"language": "az-AZ"})
    locked = await api_client.patch(f"/series/{designed.id}", json={"aspect_ratio": "9:16"})
    styled = await api_client.patch(f"/series/{designed.id}", json={"style_prompt": "ink"})

    assert body_of(changed)["language"] == "az-AZ"
    assert locked.status_code == 409
    assert details_of(locked) == {"fields": ["aspect_ratio"]}
    assert body_of(styled)["invalidations"] == []


async def test_narrator_voice_change_invalidates_narrator_lines_of_episodes_in_progress(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, completed, ada, max_ = make_completed_episode()
    in_progress = make_episode(series, [ada, max_], ProjectStage.render)
    for scene in completed.scenes:
        copy = add_cartoon_scene(in_progress, [ada, max_])
        for line in scene.lines:
            add_line(copy, None if line.character_id is None else ada)
    await save(db_session, series, completed, in_progress)

    body = body_of(await api_client.patch(f"/series/{series.id}", json={"voice_name": "Puck"}))

    # The episode in progress has no audio yet; the completed one is frozen.
    assert body["invalidations"] == []
    frozen = body_of(await api_client.get(f"/projects/{completed.id}"))
    lines = [line for scene in frozen["scenes"] for line in scene["lines"]]
    assert {line["current_audio"]["status"] for line in lines} == {"approved"}
    assert frozen["voice_name"] == "Puck"


async def test_narration_style_change_drafts_narrator_audio_in_progress(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = make_completed_episode()
    project.stage = ProjectStage.render
    await save(db_session, series, project)

    body = body_of(await api_client.patch(f"/series/{series.id}", json={"narration_style": "grim"}))

    changed = [item for item in body["invalidations"] if item["item_type"] == "line_audio"]
    narrator_audio = [
        str(line.current_audio.id)  # type: ignore[union-attr]
        for scene in project.scenes
        for line in scene.lines
        if line.character_id is None
    ]
    assert [item["item_id"] for item in changed] == narrator_audio
    assert {item["project_id"] for item in changed} == {str(project.id)}
    assert body_of(await api_client.get(f"/projects/{project.id}"))["stage"] == "voiceover"


async def test_narration_style_change_with_generating_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = make_completed_episode()
    project.stage = ProjectStage.voiceover
    project.scenes[0].lines[0].current_audio.status = CS.generating  # type: ignore[union-attr]
    await save(db_session, series, project)

    response = await api_client.patch(f"/series/{series.id}", json={"narration_style": "grim"})

    assert response.status_code == 409
    assert body_of(await api_client.get(f"/series/{series.id}"))["narration_style"] == ""


# --- Style reference images ---------------------------------------------------------------


async def test_style_images_are_detected_from_their_content(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    await save(db_session, series)
    url = f"/series/{series.id}/style-images"

    # A PNG named and declared as something else is still a PNG; WEBP and JPEG are accepted.
    png = body_of(await api_client.post(url, files=_upload(tiny_png(), "x.txt", "text/plain")), 201)
    webp = body_of(await api_client.post(url, files=_upload(WEBP, "x.png")), 201)
    jpeg = body_of(await api_client.post(url, files=_upload(JPEG, "x.gif", "image/gif")), 201)

    assert [png["mime_type"], webp["mime_type"], jpeg["mime_type"]] == [
        "image/png",
        "image/webp",
        "image/jpeg",
    ]
    assert [png["position"], webp["position"], jpeg["position"]] == [0, 1, 2]
    file = await api_client.get(png["file_url"])
    assert file.status_code == 200
    assert file.headers["content-type"] == "image/png"
    assert file.content == tiny_png()
    series_body = body_of(await api_client.get(f"/series/{series.id}"))
    assert [image["id"] for image in series_body["style_images"]] == [
        png["id"],
        webp["id"],
        jpeg["id"],
    ]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"GIF89a" + b"\x00" * 20,
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 20,
        b"%PDF-1.7",
    ],
    ids=["empty", "gif", "svg", "wav-in-riff", "pdf"],
)
async def test_other_files_are_rejected_whatever_their_name(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage, data: bytes
) -> None:
    series = make_series()
    await save(db_session, series)

    response = await api_client.post(
        f"/series/{series.id}/style-images", files=_upload(data, "style.png", "image/png")
    )

    assert response.status_code == 422
    assert not storage.resolve(f"series/{series.id}").exists()


async def test_a_style_image_over_ten_megabytes_is_413(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)
    too_big = tiny_png() + b"\x00" * (10 * 1024 * 1024)

    response = await api_client.post(f"/series/{series.id}/style-images", files=_upload(too_big))

    assert response.status_code == 413
    assert body_of(await api_client.get(f"/series/{series.id}"))["style_images"] == []


async def test_a_series_has_at_most_three_style_images(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)
    url = f"/series/{series.id}/style-images"
    for _ in range(3):
        body_of(await api_client.post(url, files=_upload(tiny_png())), 201)

    response = await api_client.post(url, files=_upload(tiny_png()))

    assert response.status_code == 409


async def test_deleting_a_style_image_renumbers_and_removes_the_file(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    await save(db_session, series)
    url = f"/series/{series.id}/style-images"
    first = body_of(await api_client.post(url, files=_upload(tiny_png())), 201)
    second = body_of(await api_client.post(url, files=_upload(WEBP)), 201)
    first_path = series.style_images[0].file_path

    response = await api_client.delete(f"{url}/{first['id']}")

    assert response.status_code == 204
    assert not storage.resolve(first_path).exists()
    images = body_of(await api_client.get(f"/series/{series.id}"))["style_images"]
    assert [(image["id"], image["position"]) for image in images] == [(second["id"], 0)]
    assert (await api_client.delete(f"{url}/{first['id']}")).status_code == 404


# --- Deletion -----------------------------------------------------------------------------


async def test_deleting_a_series_deletes_episodes_characters_and_files(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, project, _, _ = make_completed_episode()
    await save(db_session, series, project)
    await write_design_files(storage, series)
    await storage.write_bytes(f"projects/{project.id}/renders/v1.mp4", b"video")

    response = await api_client.delete(f"/series/{series.id}")

    assert response.status_code == 204
    assert (await api_client.get(f"/series/{series.id}")).status_code == 404
    assert (await api_client.get(f"/projects/{project.id}")).status_code == 404
    assert not storage.resolve(f"series/{series.id}").exists()
    assert not storage.resolve(f"projects/{project.id}").exists()


async def test_deleting_a_series_with_an_active_job_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    luna = add_character(series, "Luna")
    await save(db_session, series)
    body_of(await api_client.post(f"/characters/{luna.id}/voice/preview"), 202)

    response = await api_client.delete(f"/series/{series.id}")

    assert response.status_code == 409


async def test_missing_series_is_404(api_client: AsyncClient) -> None:
    missing = uuid.uuid4()

    responses = [
        await api_client.get(f"/series/{missing}"),
        await api_client.patch(f"/series/{missing}", json={"title": "x"}),
        await api_client.delete(f"/series/{missing}"),
        await api_client.get(f"/series/{missing}/episodes"),
        await api_client.post(f"/series/{missing}/style-images", files=_upload(tiny_png())),
    ]

    assert [response.status_code for response in responses] == [404] * 5
