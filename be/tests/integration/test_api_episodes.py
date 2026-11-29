"""API tests for episodes: creation with a cast, the cast, scenes and dialogue lines, line
audio, the storyboard's design-view references, frozen completed episodes, and reopen."""

import uuid
from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CharacterView, ContentStatus, JobStatus, ProjectStage
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.services.job_service import fail_job
from app.services.storyboard_service import reference_views_for
from app.services.voiceover_service import voice_for
from app.storage.local import LocalStorage
from app.workers.handlers import (
    JobContext,
    handle_generate_image,
    handle_generate_line_audio,
    handle_generate_script,
)
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_design,
    add_line,
    add_line_audio,
    add_scene,
    details_of,
    make_completed_episode,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeImageProvider, tiny_png
from tests.integration.series_support import body_of, run_job, save, write_design_files

CS = ContentStatus


def _reasons(body: dict[str, Any]) -> set[tuple[str, str]]:
    return {(item["item_type"], item["reason"]) for item in body["invalidations"]}


def _snapshot_as_made(project: Project) -> None:
    """Give the current images and line audio the snapshots a real generation records."""
    by_id = {character.id: character for character in project.cast}
    for scene in project.scenes:
        image = scene.current_image
        if image is not None:
            image.reference_snapshot = [
                {
                    "type": "character_design",
                    "id": str(by_id[selected.character_id].current_design(selected.view).id),  # type: ignore[union-attr]
                }
                for selected in reference_views_for(project, scene, max_references=4)
            ]
        for line in scene.lines:
            audio = line.current_audio
            if audio is not None:
                audio.prompt_snapshot = line.text
                audio.voice_snapshot, audio.style_snapshot = voice_for(project, line)


def _in_progress() -> tuple[Series, Project, Character, Character]:
    """`make_completed_episode` with the render awaiting approval (stage `render`)."""
    series, project, ada, max_ = make_completed_episode()
    project.stage = ProjectStage.render
    project.current_render.status = CS.pending_approval  # type: ignore[union-attr]
    return series, project, ada, max_


# --- Creating episodes and the cast -------------------------------------------------------


async def test_create_an_episode_with_a_cast(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada, max_ = add_character(series, "Ada"), add_character(series, "Max")
    await save(db_session, series)

    body = body_of(
        await api_client.post(
            f"/series/{series.id}/episodes",
            json={
                "title": "Beach day",
                "topic": "Ada and Max build a sandcastle.",
                "character_ids": [str(max_.id), str(ada.id)],
            },
        ),
        201,
    )

    assert (body["format"], body["series_id"], body["stage"]) == (
        "cartoon",
        str(series.id),
        "script",
    )
    assert [member["name"] for member in body["cast"]] == ["Max", "Ada"]
    # Inherited standards, no overrides.
    assert (body["language"], body["voice_name"], body["target_duration_seconds"]) == (
        "en-US",
        "Kore",
        30,
    )
    assert body["episode_overrides"] == {
        "target_duration_seconds": None,
        "is_subtitles_enabled": None,
    }
    episodes = body_of(await api_client.get(f"/series/{series.id}/episodes"))["projects"]
    assert [episode["id"] for episode in episodes] == [body["id"]]
    # The project list shows narration projects only.
    assert body_of(await api_client.get("/projects"))["projects"] == []


async def test_episode_overrides_win_over_the_series(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    await save(db_session, series)

    body = body_of(
        await api_client.post(
            f"/series/{series.id}/episodes",
            json={
                "title": "Long one",
                "topic": "x",
                "character_ids": [str(ada.id)],
                "target_duration_seconds": 90,
                "is_subtitles_enabled": True,
            },
        ),
        201,
    )

    assert (body["target_duration_seconds"], body["is_subtitles_enabled"]) == (90, True)
    reset = body_of(
        await api_client.patch(f"/projects/{body['id']}", json={"target_duration_seconds": None})
    )
    assert reset["target_duration_seconds"] == 30


async def test_cast_members_must_be_ready_characters_of_the_series(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, other = make_series(), make_series()
    ready = add_character(series, "Ada")
    unready = add_character(series, "Max", design_status=CS.pending_approval)
    stranger = add_character(other, "Zed")
    await save(db_session, series, other)
    url = f"/series/{series.id}/episodes"

    def request(*characters: Character) -> dict[str, Any]:
        return {"title": "x", "topic": "y", "character_ids": [str(c.id) for c in characters]}

    assert (await api_client.post(url, json=request(unready))).status_code == 409
    assert (await api_client.post(url, json=request(stranger))).status_code == 422
    assert (await api_client.post(url, json=request(ready, ready))).status_code == 422


async def test_an_episode_without_a_cast_is_spoken_by_the_narrator(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series = make_series()
    await save(db_session, series)

    episode = body_of(
        await api_client.post(
            f"/series/{series.id}/episodes", json={"title": "Spring sale", "topic": "Shoes"}
        ),
        201,
    )
    assert episode["cast"] == []
    job = body_of(await api_client.post(f"/projects/{episode['id']}/script/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_script, job_context)

    project = body_of(await api_client.get(f"/projects/{episode['id']}"))
    assert project["scenes"]
    for scene in project["scenes"]:
        assert scene["character_ids"] == []
        assert scene["lines"] and all(line["character_id"] is None for line in scene["lines"])


async def test_add_and_remove_cast_members(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada, max_ = add_character(series, "Ada"), add_character(series, "Max")
    project = make_episode(series, [ada])
    add_line(add_cartoon_scene(project, [ada], CS.pending_approval), ada)
    await save(db_session, series, project)

    added = body_of(
        await api_client.post(f"/projects/{project.id}/cast", json={"character_id": str(max_.id)})
    )
    again = await api_client.post(
        f"/projects/{project.id}/cast", json={"character_id": str(max_.id)}
    )
    busy = await api_client.delete(f"/projects/{project.id}/cast/{ada.id}")
    removed = await api_client.delete(f"/projects/{project.id}/cast/{max_.id}")

    assert [member["name"] for member in added["cast"]] == ["Ada", "Max"]
    assert (again.status_code, busy.status_code, removed.status_code) == (409, 409, 204)
    body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert [member["name"] for member in body["cast"]] == ["Ada"]


async def test_a_narration_cast_takes_no_unknown_character(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    """M34: a narration project casts library characters; an unknown id is not found."""
    project = make_project()
    await save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/cast", json={"character_id": str(uuid.uuid4())}
    )

    assert response.status_code == 404


async def test_an_episode_cannot_change_inherited_standards(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)

    response = await api_client.patch(f"/projects/{project.id}", json={"language": "az-AZ"})
    renamed = body_of(await api_client.patch(f"/projects/{project.id}", json={"title": "New"}))

    assert response.status_code == 422
    assert details_of(response) == {"fields": ["language"]}
    assert renamed["title"] == "New"


# --- Script generation --------------------------------------------------------------------


async def test_an_episode_script_continues_the_earlier_episodes(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    episodes = []
    for number, title in enumerate(("The storm", "The lighthouse", "The return"), start=1):
        episode = make_episode(series, [ada])
        episode.title = title
        episode.topic = f"Synopsis {number}."
        episode.created_at = datetime(2026, 10, number, tzinfo=UTC)
        episodes.append(episode)
    await save(db_session, series, *episodes)

    job = body_of(await api_client.post(f"/projects/{episodes[2].id}/script/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_script, job_context)

    call = job_context.text_provider.calls[-1]  # type: ignore[attr-defined]
    assert call["previously"] == [(1, "The storm"), (2, "The lighthouse")]


async def test_script_job_writes_dialogue_for_the_cast(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series = make_series()
    ada, max_ = add_character(series, "Ada"), add_character(series, "Max")
    add_character(series, "Zed")
    project = make_episode(series, [ada, max_])
    await save(db_session, series, project)

    job = body_of(await api_client.post(f"/projects/{project.id}/script/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_script, job_context)

    body = body_of(await api_client.get(f"/projects/{project.id}"))
    first = body["scenes"][0]
    assert first["narration"] == ""
    assert first["script_status"] == "pending_approval"
    assert first["character_ids"] == [str(ada.id), str(max_.id)]
    assert [line["character_id"] for line in first["lines"]] == [
        None,
        str(ada.id),
        str(ada.id),
        str(max_.id),
    ]
    call = job_context.text_provider.calls[-1]  # type: ignore[attr-defined]
    assert call["cast"] == ["Ada", "Max"]
    assert (call["world_description"], call["tone"], call["target_audience"]) == (
        "A small seaside town.",
        "warm, funny",
        "children 4-7",
    )
    # The series has no new characters; the script never adds any.
    assert len(body_of(await api_client.get(f"/series/{series.id}"))["characters"]) == 3


async def test_regenerating_after_line_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    project = make_episode(series, [ada])
    add_line_audio(add_line(add_cartoon_scene(project, [ada], CS.pending_approval), ada), CS.draft)
    await save(db_session, series, project)

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 409


# --- Scenes and lines ---------------------------------------------------------------------


async def test_episode_scene_takes_cast_members_not_narration(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    outsider = add_character(series, "Zed")
    project = make_episode(series, [ada])
    await save(db_session, series, project)
    url = f"/projects/{project.id}/scenes"

    created = body_of(
        await api_client.post(
            url, json={"image_prompt": "A kitchen", "character_ids": [str(ada.id)]}
        ),
        201,
    )
    with_narration = await api_client.post(url, json={"narration": "x", "image_prompt": "y"})
    not_in_cast = await api_client.post(
        url, json={"image_prompt": "y", "character_ids": [str(outsider.id)]}
    )

    assert created["scene"]["character_ids"] == [str(ada.id)]
    assert created["scene"]["lines"] == []
    assert (with_narration.status_code, not_in_cast.status_code) == (422, 422)


async def test_changing_scene_characters_invalidates_only_its_image(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, max_ = _in_progress()
    await save(db_session, series, project)
    scene = project.scenes[0]

    body = body_of(
        await api_client.patch(
            f"/scenes/{scene.id}", json={"character_ids": [str(max_.id), str(ada.id)]}
        )
    )

    assert body["scene"]["character_ids"] == [str(max_.id), str(ada.id)]
    assert body["scene"]["script_status"] == "approved"
    assert body["scene"]["current_image"]["status"] == "draft"
    assert ("image", "scene_characters_edited") in _reasons(body)


async def test_approving_an_episode_scene_without_lines_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    project = make_episode(series, [add_character(series, "Ada")])
    scene = add_cartoon_scene(project, [], CS.pending_approval)
    await save(db_session, series, project)

    response = await api_client.post(f"/scenes/{scene.id}/script/approve")

    assert response.status_code == 409


async def test_add_line_sends_the_scene_back_to_review(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, _ = _in_progress()
    await save(db_session, series, project)
    scene = project.scenes[1]

    body = body_of(
        await api_client.post(
            f"/scenes/{scene.id}/lines",
            json={"character_id": str(ada.id), "text": "Wait!", "style": "urgent", "position": 0},
        ),
        201,
    )

    assert body["line"]["position"] == 0
    assert ("scene_script", "lines_changed") in _reasons(body)
    assert ("render", "lines_changed") in _reasons(body)
    project_body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert project_body["scenes"][1]["lines"][0]["text"] == "Wait!"
    assert [line["position"] for line in project_body["scenes"][1]["lines"]] == [0, 1, 2]
    assert project_body["stage"] == "script"


async def test_a_scene_has_at_most_eight_lines(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    project = make_episode(series, [add_character(series, "Ada")])
    scene = add_cartoon_scene(project, [])
    for _ in range(8):
        add_line(scene, None)
    await save(db_session, series, project)

    response = await api_client.post(f"/scenes/{scene.id}/lines", json={"text": "One more."})

    assert response.status_code == 409


async def test_line_speaker_must_be_in_the_cast(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    outsider = add_character(series, "Zed")
    await save(db_session, series, project)

    response = await api_client.post(
        f"/scenes/{project.scenes[0].id}/lines",
        json={"character_id": str(outsider.id), "text": "Hi."},
    )

    assert response.status_code == 422


async def test_narration_scenes_have_no_lines(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    scene = add_scene(project)
    await save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/lines", json={"text": "Hi."})

    assert response.status_code == 409


async def test_line_text_edit_invalidates_script_and_line_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)
    line = project.scenes[0].lines[1]

    body = body_of(await api_client.patch(f"/lines/{line.id}", json={"text": "New words."}))

    assert body["line"]["text"] == "New words."
    assert body["line"]["current_audio"]["status"] == "draft"
    assert ("scene_script", "line_edited") in _reasons(body)
    assert ("line_audio", "line_edited") in _reasons(body)


async def test_line_style_edit_keeps_the_script_approved(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)
    line = project.scenes[0].lines[1]

    body = body_of(await api_client.patch(f"/lines/{line.id}", json={"style": "sad"}))

    assert ("line_audio", "line_style_edited") in _reasons(body)
    assert ("scene_script", "line_edited") not in _reasons(body)
    project_body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert project_body["scenes"][0]["script_status"] == "approved"


async def test_explicit_null_speaker_makes_a_narrator_line(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)
    line = project.scenes[0].lines[1]

    unchanged = body_of(await api_client.patch(f"/lines/{line.id}", json={"style": ""}))
    narrator = body_of(await api_client.patch(f"/lines/{line.id}", json={"character_id": None}))

    assert unchanged["line"]["character_id"] is not None
    assert narrator["line"]["character_id"] is None
    assert ("scene_script", "line_edited") in _reasons(narrator)


async def test_move_and_delete_lines(api_client: AsyncClient, db_session: AsyncSession) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)
    scene = project.scenes[0]
    first, _, last = scene.lines

    moved = body_of(await api_client.patch(f"/lines/{last.id}", json={"position": 0}))
    assert ("scene_script", "lines_changed") in _reasons(moved)
    assert (await api_client.delete(f"/lines/{first.id}")).status_code == 204

    lines = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"][0]["lines"]
    assert [line["id"] for line in lines] == [str(last.id), str(scene.lines[1].id)]
    assert [line["position"] for line in lines] == [0, 1]


async def test_line_with_generating_audio_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    line = project.scenes[0].lines[0]
    line.current_audio.status = CS.generating  # type: ignore[union-attr]
    await save(db_session, series, project)

    response = await api_client.delete(f"/lines/{line.id}")

    assert response.status_code == 409


# --- Frozen completed episodes and reopen -------------------------------------------------


async def test_a_completed_episode_is_frozen_until_reopened(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, _ = make_completed_episode()
    _snapshot_as_made(project)
    await save(db_session, series, project)
    scene = project.scenes[0]
    line = scene.lines[1]

    responses = [
        await api_client.patch(f"/lines/{line.id}", json={"text": "Changed."}),
        await api_client.post(f"/scenes/{scene.id}/lines", json={"text": "More."}),
        await api_client.patch(f"/scenes/{scene.id}", json={"image_prompt": "New."}),
        await api_client.post(f"/scenes/{scene.id}/image/regenerate"),
        await api_client.post(f"/lines/{line.id}/audio/regenerate"),
        await api_client.delete(f"/projects/{project.id}/cast/{ada.id}"),
    ]
    assert {response.status_code for response in responses} == {409}
    assert "reopen" in responses[0].json()["error"]["message"]

    reopened = body_of(await api_client.post(f"/projects/{project.id}/reopen"))
    assert reopened["stage"] == "render"
    assert reopened["current_render"]["status"] == "draft"
    assert _reasons(reopened) == {
        ("render", "changed_since_completed"),
        ("project_stage", "upstream_incomplete"),
    }
    assert (await api_client.patch(f"/lines/{line.id}", json={"text": "Now."})).status_code == 200


async def test_reopen_invalidates_what_changed_while_the_episode_was_frozen(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, ada, max_ = make_completed_episode()
    _snapshot_as_made(project)
    await save(db_session, series, project)

    # While the episode is completed, Ada gets a new voice; the frozen episode is untouched.
    changed = body_of(await api_client.patch(f"/characters/{ada.id}", json={"voice_name": "Puck"}))
    assert changed["invalidations"] == []
    assert body_of(await api_client.get(f"/projects/{project.id}"))["stage"] == "completed"
    # ...and Max a new three-quarter view (made and approved outside this episode).
    old_view = max_.current_design(CharacterView.three_quarter)
    assert old_view is not None
    old_view.is_current = False
    await db_session.flush()
    add_design(max_, CharacterView.three_quarter, CS.approved, version=2)
    await db_session.flush()

    body = body_of(await api_client.post(f"/projects/{project.id}/reopen"))

    def stale(item_type: str) -> set[str]:
        return {
            item["item_id"]
            for item in body["invalidations"]
            if item["item_type"] == item_type and item["reason"] == "changed_since_completed"
        }

    ada_audio = {
        str(line.current_audio.id)  # type: ignore[union-attr]
        for scene in project.scenes
        for line in scene.lines
        if line.character_id == ada.id
    }
    assert stale("line_audio") == ada_audio
    assert stale("image") == {str(scene.current_image.id) for scene in project.scenes}  # type: ignore[union-attr]
    assert body["stage"] == "storyboard"


async def test_reopen_needs_a_completed_episode(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    narration = make_project(ProjectStage.completed)
    await save(db_session, series, project, narration)

    assert (await api_client.post(f"/projects/{project.id}/reopen")).status_code == 409
    assert (await api_client.post(f"/projects/{narration.id}/reopen")).status_code == 409


# --- Line audio ---------------------------------------------------------------------------


def _voiceover_episode() -> tuple[Series, Project]:
    """Voiceover stage: scene 1 has a narrator line and Ada's line, scene 2 Max's line; no
    audio yet."""
    series = make_series()
    series.narration_style = "warm"
    ada = add_character(series, "Ada", "Kore")
    max_ = add_character(series, "Max", "Puck")
    ada.voice_style = "cheerful"
    project = make_episode(series, [ada, max_], ProjectStage.voiceover)
    first = add_cartoon_scene(project, [ada])
    add_line(first, None, "Once upon a time.")
    add_line(first, ada, "Hello!").style = "loud"
    add_line(add_cartoon_scene(project, [max_]), max_, "Hi.")
    return series, project


async def test_audio_generate_queues_one_job_per_line_with_voice_snapshots(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series, project = _voiceover_episode()
    await save(db_session, series, project)

    jobs = body_of(await api_client.post(f"/projects/{project.id}/audio/generate"), 202)["jobs"]

    assert [job["job_type"] for job in jobs] == ["generate_line_audio"] * 3
    for job in jobs:
        await run_job(db_session, job["id"], handle_generate_line_audio, job_context)
    lines = [
        line
        for scene in body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
        for line in scene["lines"]
    ]
    snapshots = [
        (line["current_audio"]["voice_snapshot"], line["current_audio"]["style_snapshot"])
        for line in lines
    ]
    assert snapshots == [
        ("Kore", "warm"),
        ("Kore", "cheerful; loud"),
        ("Puck", None),
    ]
    audio = lines[1]["current_audio"]
    assert audio["status"] == "pending_approval" and audio["duration_ms"] > 0
    assert audio["file_url"].startswith("/assets/line-audio/")
    assert (await api_client.get(audio["subtitle_url"])).status_code == 200


async def test_audio_generate_with_every_line_voiced_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    project.stage = ProjectStage.voiceover
    await save(db_session, series, project)

    response = await api_client.post(f"/projects/{project.id}/audio/generate")
    everything = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 409
    assert len(body_of(everything, 202)["jobs"]) == 5


async def test_one_line_is_regenerated_and_approved_alone(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    project.stage = ProjectStage.voiceover
    await save(db_session, series, project)
    line = project.scenes[1].lines[0]

    job = body_of(await api_client.post(f"/lines/{line.id}/audio/regenerate"), 202)

    assert job["job_type"] == "generate_line_audio"
    body = body_of(await api_client.get(f"/projects/{project.id}"))
    statuses = [
        audio["current_audio"]["status"] for scene in body["scenes"] for audio in scene["lines"]
    ]
    assert statuses.count("generating") == 1
    assert statuses.count("approved") == 4
    versions = body_of(await api_client.get(f"/lines/{line.id}/audio"))["audio"]
    assert [item["version"] for item in versions] == [2, 1]


async def test_approve_line_audio_and_a_whole_scene(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project = _voiceover_episode()
    first, second = project.scenes[0].lines
    add_line_audio(first, CS.pending_approval)
    add_line_audio(second, CS.pending_approval)
    await save(db_session, series, project)

    one = body_of(await api_client.post(f"/lines/{first.id}/audio/approve"))
    scene = body_of(await api_client.post(f"/scenes/{project.scenes[0].id}/lines/audio/approve"))
    again = await api_client.post(f"/scenes/{project.scenes[0].id}/lines/audio/approve")

    assert one["current_audio"]["status"] == "approved"
    assert {line["current_audio"]["status"] for line in scene["lines"]} == {"approved"}
    assert again.status_code == 409


async def test_episode_scenes_cannot_use_scene_level_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project, _, _ = _in_progress()
    await save(db_session, series, project)

    response = await api_client.post(f"/scenes/{project.scenes[0].id}/audio/regenerate")

    assert response.status_code == 409


async def test_a_failed_line_audio_job_fails_its_asset(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, project = _voiceover_episode()
    await save(db_session, series, project)
    jobs = body_of(await api_client.post(f"/projects/{project.id}/audio/generate"), 202)["jobs"]
    job = await db_session.get(Job, uuid.UUID(jobs[0]["id"]))
    assert job is not None
    job.status = JobStatus.running

    await fail_job(db_session, job, "TTS said no.")

    line = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"][0]["lines"][0]
    assert line["current_audio"]["status"] == "failed"
    assert line["current_audio"]["error_message"] == "TTS said no."


# --- Storyboard ---------------------------------------------------------------------------


async def test_episode_images_are_queued_together_with_design_view_references(
    api_client: AsyncClient,
    db_session: AsyncSession,
    job_context: JobContext,
    storage: LocalStorage,
) -> None:
    series = make_series()
    ada, max_, zoe = (add_character(series, name) for name in ("Ada", "Max", "Zoe"))
    project = make_episode(series, [ada, max_, zoe], ProjectStage.storyboard)
    add_line(add_cartoon_scene(project, [max_, ada]), ada)
    add_line(add_cartoon_scene(project, [zoe]), zoe)
    await save(db_session, series, project)
    await write_design_files(storage, series)
    style = body_of(
        await api_client.post(
            f"/series/{series.id}/style-images",
            files={"file": ("style.bin", tiny_png(), "application/octet-stream")},
        ),
        201,
    )

    queued = body_of(await api_client.post(f"/projects/{project.id}/images/generate"), 202)

    assert queued["is_awaiting_reference"] is False
    assert len(queued["jobs"]) == 2
    body = body_of(await api_client.get(f"/projects/{project.id}"))
    prompt = body["scenes"][0]["current_image"]["prompt_snapshot"]
    assert "- Max (reference views: main, three-quarter): Max, drawn simply." in prompt
    assert prompt.index("- Max") < prompt.index("- Ada")

    for job in queued["jobs"]:
        await run_job(db_session, job["id"], handle_generate_image, job_context)
    image_provider = job_context.image_provider
    assert isinstance(image_provider, FakeImageProvider)
    # Two characters share 4 references (2 each); one character gets all 4 views.
    assert [call["character_reference_count"] for call in image_provider.calls] == [4, 4]
    assert [call["style_reference_count"] for call in image_provider.calls] == [1, 1]
    assert [call["has_reference"] for call in image_provider.calls] == [False, False]
    first_image = project.scenes[0].current_image
    assert first_image is not None
    snapshot = first_image.reference_snapshot
    expected_designs = [
        str(character.current_design(view).id)  # type: ignore[union-attr]
        for character in (max_, ada)
        for view in (CharacterView.main, CharacterView.three_quarter)
    ]
    assert snapshot == [
        *({"type": "character_design", "id": design_id} for design_id in expected_designs),
        {"type": "style_image", "id": style["id"]},
    ]


async def test_images_of_scenes_with_an_unready_character_are_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    project = make_episode(series, [ada], ProjectStage.storyboard)
    add_line(add_cartoon_scene(project, [ada]), ada)
    side = ada.current_design(CharacterView.side)
    assert side is not None
    side.status = CS.pending_approval
    await save(db_session, series, project)

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 409
    assert "not ready" in response.json()["error"]["message"]


async def test_a_narration_project_cannot_clear_its_duration_or_set_subtitles(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    await save(db_session, project)

    cleared = await api_client.patch(
        f"/projects/{project.id}", json={"target_duration_seconds": None}
    )
    subtitles = await api_client.patch(
        f"/projects/{project.id}", json={"is_subtitles_enabled": True}
    )

    assert (cleared.status_code, subtitles.status_code) == (422, 422)


async def test_creating_a_project_with_a_format_is_422_with_a_clear_message(
    api_client: AsyncClient,
) -> None:
    request = {
        "title": "Robots",
        "topic": "A robot learns to cook",
        "language": "en-US",
        "voice_name": "Kore",
        "aspect_ratio": "16:9",
        "target_duration_seconds": 30,
    }

    for format_value in ("cartoon", "narration"):
        response = await api_client.post("/projects", json={**request, "format": format_value})
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "validation_error"
        assert "POST /series/{series_id}/episodes" in error["message"]
    assert body_of(await api_client.post("/projects", json=request), 201)["format"] == "narration"
