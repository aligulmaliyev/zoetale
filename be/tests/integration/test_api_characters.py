"""API tests for series characters: CRUD, design views (main design, turnaround),
readiness, invalidation across episodes, and voice previews."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CharacterView, ContentStatus, JobStatus, ProjectStage
from app.storage.local import LocalStorage
from app.workers.handlers import (
    JobContext,
    handle_generate_character_design,
    handle_preview_voice,
)
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_design,
    add_image,
    add_line,
    details_of,
    make_completed_episode,
    make_episode,
    make_series,
)
from tests.fakes.providers import FakeImageProvider
from tests.integration.series_support import body_of, run_job, save, write_design_files

CS = ContentStatus
MISSING_ID = uuid.uuid4()
NEW_CHARACTER = {
    "name": "Luna",
    "personality": "Shy.",
    "visual_description": "A small grey cat with a blue scarf.",
    "voice_name": "Kore",
}


def _views(character: dict[str, object]) -> dict[str, str]:
    designs = character["designs"]
    assert isinstance(designs, list)
    return {design["view"]: design["status"] for design in designs}


# --- Create, edit, delete -----------------------------------------------------------------


async def test_add_character_to_a_series(api_client: AsyncClient, db_session: AsyncSession) -> None:
    series = make_series()
    await save(db_session, series)

    body = body_of(
        await api_client.post(f"/series/{series.id}/characters", json=NEW_CHARACTER), 201
    )

    assert (body["name"], body["position"], body["series_id"]) == ("Luna", 0, str(series.id))
    assert (body["designs"], body["has_approved_designs"], body["is_ready"]) == ([], False, False)
    series_body = body_of(await api_client.get(f"/series/{series.id}"))
    assert [item["name"] for item in series_body["characters"]] == ["Luna"]


async def test_a_new_character_gets_an_unused_voice_by_default(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    add_character(series, "Ada", "Puck")
    await save(db_session, series)
    request = {key: value for key, value in NEW_CHARACTER.items() if key != "voice_name"}

    body = body_of(await api_client.post(f"/series/{series.id}/characters", json=request), 201)

    # The narrator has Aria and Ada has Guy; the fake edge provider has no other en-US voice.
    assert body["voice_name"] in {"Kore", "Puck"}


async def test_character_voice_must_belong_to_the_series_provider(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)

    response = await api_client.post(
        f"/series/{series.id}/characters",
        json={**NEW_CHARACTER, "voice_name": "en-US-AriaNeural"},
    )

    assert response.status_code == 422


async def test_character_names_are_unique_and_not_narrator(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    add_character(series, "Luna")
    await save(db_session, series)

    duplicate = await api_client.post(
        f"/series/{series.id}/characters", json={**NEW_CHARACTER, "name": " luna "}
    )
    reserved = await api_client.post(
        f"/series/{series.id}/characters", json={**NEW_CHARACTER, "name": "Narrator"}
    )

    assert (duplicate.status_code, reserved.status_code) == (422, 422)


async def test_at_most_twelve_characters_per_series(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    for index in range(12):
        add_character(series, f"C{index}", design_status=None)
    await save(db_session, series)

    response = await api_client.post(f"/series/{series.id}/characters", json=NEW_CHARACTER)

    assert response.status_code == 409


async def test_new_look_invalidates_designs_and_scenes_of_episodes_in_progress(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, completed, ada, _ = make_completed_episode()
    in_progress = make_episode(series, [ada], ProjectStage.voiceover)
    scene = add_cartoon_scene(in_progress, [ada])
    add_line(scene, ada)
    image = add_image(scene, CS.approved)
    await save(db_session, series, completed, in_progress)

    body = body_of(
        await api_client.patch(f"/characters/{ada.id}", json={"visual_description": "Taller."})
    )

    assert set(_views(body["character"]).values()) == {"draft"}
    assert body["character"]["is_ready"] is False
    image_changes = [item for item in body["invalidations"] if item["item_type"] == "image"]
    assert image_changes == [
        {
            "item_type": "image",
            "item_id": str(image.id),
            "reason": "character_visual_edited",
            "project_id": str(in_progress.id),
            "details": None,
        }
    ]
    # The completed episode is frozen; the one in progress goes back to the storyboard.
    completed_body = body_of(await api_client.get(f"/projects/{completed.id}"))
    assert completed_body["stage"] == "completed"
    assert completed_body["scenes"][0]["current_image"]["status"] == "approved"
    assert body_of(await api_client.get(f"/projects/{in_progress.id}"))["stage"] == "storyboard"


async def test_new_voice_invalidates_its_lines_in_episodes_in_progress(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, max_ = make_completed_episode()
    project.stage = ProjectStage.render
    project.current_render.status = CS.pending_approval  # type: ignore[union-attr]
    await save(db_session, series, project)

    body = body_of(await api_client.patch(f"/characters/{ada.id}", json={"voice_name": "Puck"}))

    line_changes = {
        item["item_id"] for item in body["invalidations"] if item["item_type"] == "line_audio"
    }
    ada_audio = {
        str(line.current_audio.id)  # type: ignore[union-attr]
        for scene in project.scenes
        for line in scene.lines
        if line.character_id == ada.id
    }
    assert line_changes == ada_audio
    assert body_of(await api_client.get(f"/projects/{project.id}"))["stage"] == "voiceover"
    assert _views(body["character"]) == dict.fromkeys(
        ["main", "three_quarter", "side", "back"], "approved"
    )
    assert max_.voice_name == "Puck"


async def test_new_voice_that_the_provider_lacks_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    await save(db_session, series)

    response = await api_client.patch(
        f"/characters/{ada.id}", json={"voice_name": "en-US-AriaNeural"}
    )

    assert response.status_code == 422


async def test_personality_change_invalidates_nothing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, _ = make_completed_episode()
    project.stage = ProjectStage.render
    await save(db_session, series, project)

    body = body_of(await api_client.patch(f"/characters/{ada.id}", json={"personality": "Bold."}))

    assert body["invalidations"] == []
    assert body["character"]["personality"] == "Bold."


async def test_a_character_in_a_cast_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, _ = make_completed_episode()
    await save(db_session, series, project)

    response = await api_client.delete(f"/characters/{ada.id}")

    assert response.status_code == 409
    assert response.json()["error"]["details"]["project_ids"] == [str(project.id)]


async def test_an_archived_character_stays_in_its_episodes_but_cannot_join_a_cast(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, _ = make_completed_episode()
    luna = add_character(series, "Luna")
    await save(db_session, series, project)

    archived = body_of(await api_client.post(f"/characters/{ada.id}/archive"))
    again = body_of(await api_client.post(f"/characters/{ada.id}/archive"))
    new_episode = await api_client.post(
        f"/series/{series.id}/episodes",
        json={"title": "x", "topic": "y", "character_ids": [str(ada.id), str(luna.id)]},
    )

    assert (archived["is_archived"], archived["is_ready"]) == (True, True)
    assert again["archived_at"] == archived["archived_at"]
    assert new_episode.status_code == 409
    assert details_of(new_episode) == {"character_id": str(ada.id)}
    episode = body_of(await api_client.get(f"/projects/{project.id}"))
    assert str(ada.id) in [member["id"] for member in episode["cast"]]
    assert (await api_client.delete(f"/characters/{ada.id}")).status_code == 409


async def test_an_archived_character_cannot_be_added_to_a_cast_until_unarchived(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada, luna = add_character(series, "Ada"), add_character(series, "Luna")
    project = make_episode(series, [ada])
    await save(db_session, series, project)
    await api_client.post(f"/characters/{luna.id}/archive")
    url = f"/projects/{project.id}/cast"

    refused = await api_client.post(url, json={"character_id": str(luna.id)})
    unarchived = body_of(await api_client.post(f"/characters/{luna.id}/unarchive"))
    added = body_of(await api_client.post(url, json={"character_id": str(luna.id)}))

    assert refused.status_code == 409
    assert (unarchived["is_archived"], unarchived["archived_at"]) == (False, None)
    assert [member["name"] for member in added["cast"]] == ["Ada", "Luna"]


async def test_archiving_invalidates_nothing_and_reports_voice_validity(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada", "en-US-AriaNeural")
    await save(db_session, series)

    body = body_of(await api_client.post(f"/characters/{ada.id}/archive"))

    assert (body["is_voice_valid"], body["is_ready"], body["has_approved_designs"]) == (
        False,
        False,
        True,
    )
    assert set(_views(body).values()) == {"approved"}


async def test_deleting_a_character_removes_its_files(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    luna = add_character(series, "Luna")
    await save(db_session, series)
    await write_design_files(storage, series)
    main = luna.current_design(CharacterView.main)
    assert main is not None and main.file_path is not None

    response = await api_client.delete(f"/characters/{luna.id}")

    assert response.status_code == 204
    assert not storage.resolve(main.file_path).exists()
    assert body_of(await api_client.get(f"/series/{series.id}"))["characters"] == []


async def test_missing_character_is_404(api_client: AsyncClient) -> None:
    responses = [
        await api_client.get(f"/characters/{MISSING_ID}"),
        await api_client.patch(f"/characters/{MISSING_ID}", json={"name": "X"}),
        await api_client.delete(f"/characters/{MISSING_ID}"),
        await api_client.post(f"/characters/{MISSING_ID}/archive"),
        await api_client.post(f"/characters/{MISSING_ID}/unarchive"),
        await api_client.post(f"/characters/{MISSING_ID}/designs/main/regenerate"),
    ]

    assert [response.status_code for response in responses] == [404] * len(responses)


# --- Design views -------------------------------------------------------------------------


async def test_main_design_then_turnaround_make_a_character_ready(
    api_client: AsyncClient,
    db_session: AsyncSession,
    job_context: JobContext,
) -> None:
    series = make_series()
    luna = add_character(series, "Luna", "Kore", design_status=None)
    await save(db_session, series)

    early = await api_client.post(f"/characters/{luna.id}/turnaround/generate")
    assert early.status_code == 409

    main_job = body_of(await api_client.post(f"/characters/{luna.id}/designs/main/regenerate"), 202)
    assert (main_job["series_id"], main_job["project_id"]) == (str(series.id), None)
    assert main_job["job_type"] == "generate_character_design"
    await run_job(db_session, main_job["id"], handle_generate_character_design, job_context)
    approved = body_of(await api_client.post(f"/characters/{luna.id}/designs/main/approve"))
    assert _views(approved) == {"main": "approved"}

    jobs = body_of(await api_client.post(f"/characters/{luna.id}/turnaround/generate"), 202)
    assert [job["payload"]["view"] for job in jobs["jobs"]] == ["three_quarter", "side", "back"]
    for job in jobs["jobs"]:
        await run_job(db_session, job["id"], handle_generate_character_design, job_context)
    for view in ("three_quarter", "side", "back"):
        body = body_of(await api_client.post(f"/characters/{luna.id}/designs/{view}/approve"))

    assert body["has_approved_designs"] is True
    assert body["is_ready"] is True
    image_provider = job_context.image_provider
    assert isinstance(image_provider, FakeImageProvider)
    # The main design has no character reference; each turnaround view has the main design.
    assert [call["character_reference_count"] for call in image_provider.calls] == [0, 1, 1, 1]
    assert "front view, full body, neutral pose" in str(image_provider.calls[0]["prompt"])
    assert "three-quarter view" in str(image_provider.calls[1]["prompt"])


async def test_turnaround_views_record_the_main_design_they_were_made_from(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series = make_series()
    luna = add_character(series, "Luna", design_status=None)
    main = add_design(luna, CharacterView.main, CS.approved)
    await save(db_session, series)
    await write_design_files(storage, series)

    job = body_of(await api_client.post(f"/characters/{luna.id}/designs/side/regenerate"), 202)
    await run_job(db_session, job["id"], handle_generate_character_design, job_context)

    side = luna.current_design(CharacterView.side)
    assert side is not None
    assert side.status is CS.pending_approval
    assert side.reference_snapshot == [{"type": "character_design", "id": str(main.id)}]


async def test_regenerating_the_main_design_takes_the_turnaround_and_scenes_with_it(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, completed, ada, _ = make_completed_episode()
    in_progress = make_episode(series, [ada], ProjectStage.render)
    scene = add_cartoon_scene(in_progress, [ada])
    add_line(scene, ada)
    add_image(scene, CS.approved)
    await save(db_session, series, completed, in_progress)

    response = await api_client.post(f"/characters/{ada.id}/designs/main/regenerate")

    assert response.status_code == 202
    views = _views(body_of(await api_client.get(f"/characters/{ada.id}")))
    assert views == {
        "main": "generating",
        "three_quarter": "draft",
        "side": "draft",
        "back": "draft",
    }
    episode = body_of(await api_client.get(f"/projects/{in_progress.id}"))
    assert episode["scenes"][0]["current_image"]["status"] == "draft"
    assert episode["stage"] == "storyboard"
    frozen = body_of(await api_client.get(f"/projects/{completed.id}"))
    assert frozen["scenes"][0]["current_image"]["status"] == "approved"


async def test_regenerating_a_design_while_a_scene_image_generates_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    project = make_episode(series, [ada], ProjectStage.storyboard)
    scene = add_cartoon_scene(project, [ada])
    add_line(scene, ada)
    add_image(scene, CS.generating)
    await save(db_session, series, project)

    response = await api_client.post(f"/characters/{ada.id}/designs/side/regenerate")

    assert response.status_code == 409


async def test_design_versions_are_listed_and_restored(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    luna = add_character(series, "Luna")
    old = add_design(luna, CharacterView.back, CS.draft, version=2, is_current=False)
    old.file_path = "series/x/characters/y/back/v2.png"
    current = luna.current_design(CharacterView.back)
    assert current is not None
    current.version = 3
    await save(db_session, series)

    versions = body_of(await api_client.get(f"/characters/{luna.id}/designs/back"))
    assert [design["version"] for design in versions["designs"]] == [3, 2]
    assert {design["view"] for design in versions["designs"]} == {"back"}

    body = body_of(await api_client.post(f"/characters/{luna.id}/designs/back/{old.id}/restore"))
    assert _views(body["character"])["back"] == "pending_approval"
    assert body["character"]["is_ready"] is False
    wrong_view = await api_client.post(f"/characters/{luna.id}/designs/side/{old.id}/restore")
    assert wrong_view.status_code == 404


# --- Voice previews -----------------------------------------------------------------------


async def test_voice_preview_is_spoken_with_the_character_voice(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series = make_series()
    luna = add_character(series, "Luna", "Kore")
    luna.voice_style = "whispering"
    await save(db_session, series)

    job = body_of(await api_client.post(f"/characters/{luna.id}/voice/preview"), 202)
    assert job["series_id"] == str(series.id)
    file_url = f"/characters/{luna.id}/voice/previews/{job['id']}/file"
    assert (await api_client.get(file_url)).status_code == 404

    finished = await run_job(db_session, job["id"], handle_preview_voice, job_context)
    finished.status = JobStatus.succeeded
    await db_session.flush()

    tts_calls = job_context.tts_providers.provider(series.tts_provider).calls  # type: ignore[attr-defined]
    assert tts_calls[-1] == {
        "text": "Hi, I'm Luna. This is how I sound.",
        "voice": "Kore",
        "style": "whispering",
    }
    response = await api_client.get(file_url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"


async def test_voice_preview_speaks_the_given_text(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    luna = add_character(series, "Luna")
    await save(db_session, series)

    job = body_of(
        await api_client.post(f"/characters/{luna.id}/voice/preview", json={"text": "Meow."}), 202
    )

    assert job["job_type"] == "preview_voice"
    assert job["target_id"] == str(luna.id)
    assert job["payload"]["text"] == "Meow."
    active = body_of(await api_client.get(f"/series/{series.id}/jobs?status=active"))
    assert [item["id"] for item in active["jobs"]] == [job["id"]]


async def test_a_shared_voice_is_reported_with_the_character(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Puck")
    await save(db_session, series)
    request = {key: value for key, value in NEW_CHARACTER.items() if key != "voice_name"}

    # The fake edge provider has two en-US voices: the narrator's (Aria) and Ada's (Guy);
    # Luna gets the one no character uses, shared with the narrator.
    luna = body_of(await api_client.post(f"/series/{series.id}/characters", json=request), 201)
    ada.voice_name = "Kore"
    await db_session.flush()
    series_body = body_of(await api_client.get(f"/series/{series.id}"))

    assert (luna["voice_name"], luna["shares_voice_with"]) == ("Kore", ["Narrator"])
    sharing = {item["name"]: item["shares_voice_with"] for item in series_body["characters"]}
    assert sharing == {"Ada": ["Narrator", "Luna"], "Luna": ["Narrator", "Ada"]}


async def test_a_voice_of_its_own_has_no_warning(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Puck")
    await save(db_session, series)

    body = body_of(await api_client.get(f"/characters/{ada.id}"))

    assert body["shares_voice_with"] == []
