"""API tests for /projects endpoints (the job runner does not run here)."""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus, JobType, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.storage.local import LocalStorage, project_dir_path
from tests.factories import (
    TEST_OWNER_ID,
    add_audio,
    add_clip,
    add_image,
    add_render,
    add_scene,
    details_of,
    make_completed_project,
    make_episode,
    make_project,
    make_series,
)

NEW_PROJECT = {
    "title": "Volcanoes",
    "topic": "How volcanoes work",
    "language": "en-US",
    "voice_name": "Kore",
    "aspect_ratio": "16:9",
    "target_duration_seconds": 30,
    "style_prompt": "watercolor",
}
MISSING_ID = uuid.uuid4()


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


def _assert_error(response_json: dict[str, object], code: str) -> None:
    error = response_json["error"]
    assert isinstance(error, dict)
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], dict)


async def _jobs(db_session: AsyncSession, project: Project) -> list[Job]:
    return list((await db_session.scalars(select(Job).where(Job.project_id == project.id))).all())


# --- CRUD ---------------------------------------------------------------------------------


async def test_create_project(api_client: AsyncClient) -> None:
    response = await api_client.post("/projects", json=NEW_PROJECT)

    assert response.status_code == 201
    body = response.json()
    assert {key: body[key] for key in NEW_PROJECT} == NEW_PROJECT
    assert body["stage"] == "script"
    assert body["scenes"] == []
    assert body["current_render"] is None
    uuid.UUID(body["id"])


async def test_kit_text_is_a_narration_setting_that_invalidates_nothing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    created = await api_client.post("/projects", json={**NEW_PROJECT, "allow_kit_text": True})
    assert created.json()["allow_kit_text"] is True
    project = await _save(db_session, make_completed_project())

    response = await api_client.patch(f"/projects/{project.id}", json={"allow_kit_text": True})

    assert response.status_code == 200
    assert response.json()["allow_kit_text"] is True
    assert response.json()["invalidations"] == []
    series = make_series()
    db_session.add(series)
    episode = await _save(db_session, make_episode(series, []))
    refused = await api_client.patch(f"/projects/{episode.id}", json={"allow_kit_text": True})
    assert refused.status_code == 422
    assert details_of(refused) == {"fields": ["allow_kit_text"]}


async def test_create_project_rejects_invalid_input_with_error_envelope(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post("/projects", json={**NEW_PROJECT, "aspect_ratio": "4:3"})

    assert response.status_code == 422
    _assert_error(response.json(), "validation_error")


async def test_list_projects(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, make_completed_project(scene_count=2))

    response = await api_client.get("/projects")

    assert response.status_code == 200
    summary = next(item for item in response.json()["projects"] if item["id"] == str(project.id))
    assert summary["scene_count"] == 2
    assert summary["stage"] == "completed"


async def test_read_project_with_scenes_and_current_assets(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project(scene_count=2))

    response = await api_client.get(f"/projects/{project.id}")

    assert response.status_code == 200
    body = response.json()
    assert [scene["position"] for scene in body["scenes"]] == [0, 1]
    assert body["scenes"][0]["current_image"]["status"] == "approved"
    assert body["scenes"][0]["current_audio"]["status"] == "approved"
    assert body["current_render"]["status"] == "approved"


async def test_read_missing_project_is_404(api_client: AsyncClient) -> None:
    response = await api_client.get(f"/projects/{MISSING_ID}")

    assert response.status_code == 404
    _assert_error(response.json(), "not_found")


async def test_unknown_route_uses_error_envelope(api_client: AsyncClient) -> None:
    response = await api_client.get("/nothing-here")

    assert response.status_code == 404
    _assert_error(response.json(), "not_found")


async def test_update_project_settings(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, make_project())

    response = await api_client.patch(
        f"/projects/{project.id}", json={"title": "New title", "language": "az-AZ"}
    )

    assert response.status_code == 200
    assert response.json()["title"] == "New title"
    assert response.json()["language"] == "az-AZ"


async def test_update_voice_and_style_after_script_is_allowed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.patch(
        f"/projects/{project.id}",
        json={"voice_name": "Puck", "style_prompt": "ink", "language": "en-US"},
    )

    assert response.status_code == 200
    assert response.json()["voice_name"] == "Puck"


async def test_update_locked_setting_after_script_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.patch(f"/projects/{project.id}", json={"aspect_ratio": "9:16"})

    assert response.status_code == 409
    _assert_error(response.json(), "invalid_transition")
    assert details_of(response) == {"fields": ["aspect_ratio"]}


async def test_update_missing_project_is_404(api_client: AsyncClient) -> None:
    response = await api_client.patch(f"/projects/{MISSING_ID}", json={"title": "x"})

    assert response.status_code == 404


async def test_delete_project_removes_row_and_folder(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _save(db_session, make_completed_project())
    folder = storage.resolve(project_dir_path(project.id))
    folder.mkdir(parents=True)
    (folder / "file.txt").write_text("x")

    response = await api_client.delete(f"/projects/{project.id}")

    assert response.status_code == 204
    assert not folder.exists()
    assert (await api_client.get(f"/projects/{project.id}")).status_code == 404


async def test_delete_project_with_active_job_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())
    await api_client.post(f"/projects/{project.id}/script/generate")

    response = await api_client.delete(f"/projects/{project.id}")

    assert response.status_code == 409


async def test_delete_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.delete(f"/projects/{MISSING_ID}")).status_code == 404


# --- Advance ------------------------------------------------------------------------------


async def test_advance_moves_one_stage_forward(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/advance")

    assert response.status_code == 200
    assert response.json()["stage"] == "storyboard"


async def test_advance_with_unmet_gate_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/advance")

    assert response.status_code == 409
    _assert_error(response.json(), "invalid_transition")


async def test_advance_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/advance")).status_code == 404


# --- Script -------------------------------------------------------------------------------


async def test_generate_script_queues_a_job(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 202
    job = response.json()
    assert job["job_type"] == "generate_script"
    assert job["status"] == "queued"
    assert job["project_id"] == str(project.id)
    assert job["attempts"] == 0
    assert len(await _jobs(db_session, project)) == 1


async def test_generate_script_twice_while_queued_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())
    await api_client.post(f"/projects/{project.id}/script/generate")

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 409


async def test_regenerate_script_with_only_unapproved_scenes_is_accepted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project, ContentStatus.pending_approval)
    add_scene(project, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 202


async def test_regenerate_script_with_an_approved_scene_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project, ContentStatus.pending_approval)
    add_scene(project, ContentStatus.approved)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 409


async def test_regenerate_script_when_scenes_have_media_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    scene = add_scene(project, ContentStatus.pending_approval)
    add_image(scene, ContentStatus.draft)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/script/generate")

    assert response.status_code == 409


async def test_generate_script_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/script/generate")).status_code == 404


async def test_approve_all_scripts(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project()
    add_scene(project, ContentStatus.pending_approval)
    add_scene(project, ContentStatus.approved)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/script/approve")

    assert response.status_code == 200
    assert [scene["script_status"] for scene in response.json()["scenes"]] == [
        "approved",
        "approved",
    ]


async def test_approve_all_scripts_without_scenes_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())

    response = await api_client.post(f"/projects/{project.id}/script/approve")

    assert response.status_code == 409


async def test_approve_all_scripts_while_script_job_is_active_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project, ContentStatus.pending_approval)
    await _save(db_session, project)
    await api_client.post(f"/projects/{project.id}/script/generate")

    response = await api_client.post(f"/projects/{project.id}/script/approve")

    assert response.status_code == 409


async def test_approve_all_scripts_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/script/approve")).status_code == 404


# --- Scenes -------------------------------------------------------------------------------


async def test_add_scene_at_position(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project()
    add_scene(project)
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/scenes",
        json={"narration": "New.", "image_prompt": "A new shot", "position": 1},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["scene"]["position"] == 1
    assert body["scene"]["script_status"] == "pending_approval"
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert [scene["narration"] for scene in project_body["scenes"]] == [
        "Lava flows.",
        "New.",
        "Lava flows.",
    ]
    assert [scene["position"] for scene in project_body["scenes"]] == [0, 1, 2]


async def test_add_scene_invalidates_render_and_moves_stage_back(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())

    response = await api_client.post(
        f"/projects/{project.id}/scenes", json={"narration": "More.", "image_prompt": "More"}
    )

    assert response.status_code == 201
    item_types = {item["item_type"] for item in response.json()["invalidations"]}
    assert item_types == {"render", "project_stage"}
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert project_body["stage"] == "script"
    assert project_body["current_render"]["status"] == "draft"


async def test_add_scene_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project()
    project.current_render.status = ContentStatus.generating  # type: ignore[union-attr]
    await _save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/scenes", json={"narration": "x", "image_prompt": "y"}
    )

    assert response.status_code == 409


async def test_add_scene_with_position_out_of_range_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/scenes",
        json={"narration": "x", "image_prompt": "y", "position": 5},
    )

    assert response.status_code == 422
    _assert_error(response.json(), "invalid_input")


async def test_add_scene_to_missing_project_is_404(api_client: AsyncClient) -> None:
    response = await api_client.post(
        f"/projects/{MISSING_ID}/scenes", json={"narration": "x", "image_prompt": "y"}
    )

    assert response.status_code == 404


# --- Images -------------------------------------------------------------------------------


def _storyboard_project(scene_count: int = 3) -> Project:
    project = make_project(ProjectStage.storyboard)
    for _ in range(scene_count):
        add_scene(project)
    return project


async def test_generate_images_queues_only_scene_1_first(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _storyboard_project())

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 202
    body = response.json()
    assert body["is_awaiting_reference"] is True
    assert len(body["jobs"]) == 1
    job = body["jobs"][0]
    assert job["job_type"] == "generate_image"
    assert job["payload"]["scene_id"] == str(project.scenes[0].id)
    image = project.scenes[0].current_image
    assert image is not None and image.status is ContentStatus.generating
    assert job["target_id"] == str(image.id)
    assert project.scenes[1].current_image is None


async def test_generate_images_while_scene_1_awaits_approval_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _storyboard_project()
    add_image(project.scenes[0], ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 409
    assert "scene 1" in response.json()["error"]["message"]


async def test_generate_images_after_scene_1_is_approved_queues_the_rest(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _storyboard_project()
    add_image(project.scenes[0], ContentStatus.approved)
    add_image(project.scenes[2], ContentStatus.failed)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 202
    body = response.json()
    assert body["is_awaiting_reference"] is False
    assert [job["payload"]["scene_id"] for job in body["jobs"]] == [
        str(project.scenes[1].id),
        str(project.scenes[2].id),
    ]
    assert body["jobs"][1]["payload"]["version"] == 2


async def test_generate_images_with_skip_reference_queues_every_scene(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _storyboard_project())

    response = await api_client.post(
        f"/projects/{project.id}/images/generate", json={"skip_reference": True}
    )

    assert response.status_code == 202
    assert len(response.json()["jobs"]) == 3


async def test_generate_images_when_every_scene_has_one_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _storyboard_project(scene_count=2)
    add_image(project.scenes[0], ContentStatus.approved)
    add_image(project.scenes[1], ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 409


async def test_generate_images_before_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    add_scene(project)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/images/generate")

    assert response.status_code == 409
    assert response.json()["error"]["details"]["required_stage"] == "storyboard"


async def test_generate_images_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/images/generate")).status_code == 404


# --- Audio --------------------------------------------------------------------------------


def _voiceover_project() -> Project:
    project = make_project(ProjectStage.voiceover)
    for _ in range(2):
        add_image(add_scene(project), ContentStatus.approved)
    return project


async def test_generate_audio_queues_a_job_per_scene_lacking_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _voiceover_project()
    add_audio(project.scenes[1], ContentStatus.approved)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/audio/generate")

    assert response.status_code == 202
    jobs = response.json()["jobs"]
    assert [job["job_type"] for job in jobs] == ["generate_audio"]
    assert jobs[0]["payload"]["scene_id"] == str(project.scenes[0].id)


async def test_generate_audio_when_every_scene_has_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _voiceover_project()
    for scene in project.scenes:
        add_audio(scene, ContentStatus.pending_approval)
    await _save(db_session, project)

    assert (await api_client.post(f"/projects/{project.id}/audio/generate")).status_code == 409


async def test_generate_audio_before_the_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.script)
    add_scene(project)
    await _save(db_session, project)

    assert (await api_client.post(f"/projects/{project.id}/audio/generate")).status_code == 409


async def test_generate_audio_in_parallel_with_the_storyboard(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _storyboard_project())

    response = await api_client.post(f"/projects/{project.id}/audio/generate")

    assert response.status_code == 202
    body = (await api_client.get(f"/projects/{project.id}")).json()
    assert body["stage"] == "storyboard"
    assert {scene["current_audio"]["status"] for scene in body["scenes"]} == {"generating"}


async def test_generate_audio_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/audio/generate")).status_code == 404


# --- Render -------------------------------------------------------------------------------


def _render_project() -> Project:
    project = make_project(ProjectStage.render)
    for _ in range(2):
        scene = add_scene(project)
        add_image(scene, ContentStatus.approved).file_path = "image.png"
        audio = add_audio(scene, ContentStatus.approved)
        audio.file_path, audio.duration_ms = "audio.mp3", 1000
        clip = add_clip(scene, ContentStatus.approved)
        clip.file_path, clip.duration_ms = "clip.mp4", 4000
    return project


async def test_render_queues_a_job(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, _render_project())

    response = await api_client.post(
        f"/projects/{project.id}/render", json={"burn_subtitles": True}
    )

    assert response.status_code == 202
    job = response.json()
    assert job["job_type"] == "render_video"
    assert job["payload"] == {
        "version": 1,
        "burn_subtitles": True,
        "caption_style": "plain",
        # M42: the owner (an admin: the top plan) may render at 1080p.
        "max_resolution": "1080p",
    }
    render = project.current_render
    assert render is not None and render.status is ContentStatus.generating


async def test_render_twice_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _render_project())
    await api_client.post(f"/projects/{project.id}/render")

    assert (await api_client.post(f"/projects/{project.id}/render")).status_code == 409


async def test_render_before_render_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiceover_project())

    assert (await api_client.post(f"/projects/{project.id}/render")).status_code == 409


async def test_render_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/projects/{MISSING_ID}/render")).status_code == 404


async def test_approve_render_completes_the_project(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _render_project()
    add_render(project, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/projects/{project.id}/render/approve")

    assert response.status_code == 200
    assert response.json()["stage"] == "completed"
    assert response.json()["current_render"]["status"] == "approved"


async def test_approve_render_that_is_generating_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _render_project()
    add_render(project, ContentStatus.generating)
    await _save(db_session, project)

    assert (await api_client.post(f"/projects/{project.id}/render/approve")).status_code == 409


async def test_approve_render_without_render_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _render_project())

    assert (await api_client.post(f"/projects/{project.id}/render/approve")).status_code == 404


# --- Jobs ---------------------------------------------------------------------------------


async def test_list_active_jobs(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, make_project())
    queued = (await api_client.post(f"/projects/{project.id}/script/generate")).json()
    finished = Job(owner_id=TEST_OWNER_ID, job_type=JobType.generate_script, project_id=project.id)
    db_session.add(finished)
    await db_session.flush()
    finished.status = JobStatus.succeeded
    await db_session.flush()

    active = await api_client.get(f"/projects/{project.id}/jobs", params={"status": "active"})
    everything = await api_client.get(f"/projects/{project.id}/jobs")

    assert active.status_code == 200
    assert [job["id"] for job in active.json()["jobs"]] == [queued["id"]]
    assert len(everything.json()["jobs"]) == 2


async def test_list_jobs_with_unknown_status_filter_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_project())

    response = await api_client.get(f"/projects/{project.id}/jobs", params={"status": "done"})

    assert response.status_code == 422


async def test_list_jobs_for_missing_project_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.get(f"/projects/{MISSING_ID}/jobs")).status_code == 404
