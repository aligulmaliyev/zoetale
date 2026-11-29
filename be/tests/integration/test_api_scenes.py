"""API tests for /scenes endpoints (the job runner does not run here)."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.project import Project
from app.services.storyboard_service import RECURRING_SUBJECT_LINE, scene_image_prompt
from app.storage.local import LocalStorage, scene_dir_paths
from tests.factories import (
    add_audio,
    add_image,
    add_scene,
    details_of,
    make_completed_project,
    make_project,
)

MISSING_ID = uuid.uuid4()


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


# --- Edit ---------------------------------------------------------------------------------


async def test_edit_narration_invalidates_audio_render_and_stage(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())
    scene = project.scenes[0]

    response = await api_client.patch(f"/scenes/{scene.id}", json={"narration": "New words."})

    assert response.status_code == 200
    body = response.json()
    assert body["scene"]["narration"] == "New words."
    assert body["scene"]["script_status"] == "pending_approval"
    assert body["scene"]["current_audio"]["status"] == "draft"
    assert body["scene"]["current_image"]["status"] == "approved"
    reasons = {(item["item_type"], item["reason"]) for item in body["invalidations"]}
    assert reasons == {
        ("scene_script", "narration_edited"),
        ("audio", "narration_edited"),
        ("render", "audio_changed"),
        ("project_stage", "upstream_incomplete"),
    }
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert project_body["stage"] == "script"


async def test_edit_image_prompt_invalidates_image_but_keeps_script_approved(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())
    scene = project.scenes[0]

    response = await api_client.patch(f"/scenes/{scene.id}", json={"image_prompt": "A calm lake"})

    assert response.status_code == 200
    body = response.json()
    assert body["scene"]["image_prompt"] == "A calm lake"
    assert body["scene"]["script_status"] == "approved"
    assert body["scene"]["current_image"]["status"] == "draft"
    assert body["scene"]["current_audio"]["status"] == "approved"
    reasons = {(item["item_type"], item["reason"]) for item in body["invalidations"]}
    assert reasons == {
        ("image", "image_prompt_edited"),
        ("render", "image_changed"),
        ("clip", "image_changed"),
        ("project_stage", "upstream_incomplete"),
    }
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert project_body["stage"] == "storyboard"


async def test_switching_the_background_crowd_sends_the_image_to_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())
    scene = project.scenes[0]

    response = await api_client.patch(f"/scenes/{scene.id}", json={"has_background_crowd": True})

    assert response.status_code == 200
    body = response.json()
    assert body["scene"]["has_background_crowd"] is True
    assert body["scene"]["current_image"]["status"] == "draft"
    assert body["scene"]["script_status"] == "approved"
    assert ("image", "background_crowd_changed") in {
        (item["item_type"], item["reason"]) for item in body["invalidations"]
    }
    again = await api_client.patch(f"/scenes/{scene.id}", json={"has_background_crowd": True})
    assert again.json()["invalidations"] == []


async def test_an_image_drawn_without_the_crowd_cannot_be_used_again_with_it(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project()
    scene = project.scenes[0]
    assert scene.current_image is not None
    scene.current_image.file_path = "images/scene/v1.png"
    await _save(db_session, project)
    await api_client.patch(f"/scenes/{scene.id}", json={"has_background_crowd": True})

    response = await api_client.post(f"/scenes/{scene.id}/image/reuse")

    assert response.status_code == 409
    assert "background_crowd" in details_of(response)["changed"]


async def test_an_image_drawn_with_a_subject_name_in_its_prompt_can_be_used_again(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    # Before release 1.9 the prompt carried the recurring subject's name; now only its look.
    project = make_completed_project()
    subject_id = str(uuid.uuid4())
    project.recurring_subjects = [
        {"id": subject_id, "name": "Linesman", "description": "a man in a yellow shirt"}
    ]
    scene = project.scenes[0]
    scene.subject_ids = [subject_id]
    image = scene.current_image
    assert image is not None
    prompt = scene_image_prompt(project, scene, 4)
    assert "Linesman" not in prompt and "a man in a yellow shirt" in prompt
    image.prompt_snapshot = prompt.replace(
        f"{RECURRING_SUBJECT_LINE} a man", f"{RECURRING_SUBJECT_LINE} Linesman: a man"
    )
    image.file_path = "images/scene/v1.png"
    image.status = ContentStatus.draft
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/image/reuse")

    assert response.status_code == 200, response.json()


async def test_switching_the_background_crowd_while_the_image_generates_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.generating)
    await _save(db_session, project)

    response = await api_client.patch(f"/scenes/{scene.id}", json={"has_background_crowd": True})

    assert response.status_code == 409


async def test_edit_with_same_text_changes_nothing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())
    scene = project.scenes[0]

    response = await api_client.patch(f"/scenes/{scene.id}", json={"narration": scene.narration})

    assert response.status_code == 200
    assert response.json()["invalidations"] == []
    assert response.json()["scene"]["script_status"] == "approved"


async def test_edit_image_prompt_while_image_is_generating_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.generating)
    await _save(db_session, project)

    response = await api_client.patch(f"/scenes/{scene.id}", json={"image_prompt": "Other"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_transition"


async def test_edit_while_script_job_is_active_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    scene = add_scene(project, ContentStatus.pending_approval)
    await _save(db_session, project)
    await api_client.post(f"/projects/{project.id}/script/generate")

    response = await api_client.patch(f"/scenes/{scene.id}", json={"narration": "x"})

    assert response.status_code == 409


async def test_reorder_scene(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = await _save(db_session, make_completed_project(scene_count=3))
    first, second, third = project.scenes

    response = await api_client.patch(f"/scenes/{third.id}", json={"position": 0})

    assert response.status_code == 200
    assert response.json()["scene"]["position"] == 0
    assert {item["item_type"] for item in response.json()["invalidations"]} == {
        "render",
        "project_stage",
    }
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert [scene["id"] for scene in project_body["scenes"]] == [
        str(third.id),
        str(first.id),
        str(second.id),
    ]
    assert project_body["stage"] == "render"
    assert project_body["current_render"]["status"] == "draft"


async def test_reorder_to_invalid_position_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project(scene_count=2))

    response = await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"position": 2})

    assert response.status_code == 422


async def test_reorder_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project(scene_count=2)
    project.current_render.status = ContentStatus.generating  # type: ignore[union-attr]
    await _save(db_session, project)

    response = await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"position": 1})

    assert response.status_code == 409


async def test_edit_with_empty_narration_is_422(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, make_completed_project())

    response = await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"narration": ""})

    assert response.status_code == 422


async def test_edit_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (
        await api_client.patch(f"/scenes/{MISSING_ID}", json={"narration": "x"})
    ).status_code == 404


# --- Delete -------------------------------------------------------------------------------


async def test_delete_scene_renumbers_and_removes_media(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _save(db_session, make_completed_project(scene_count=3))
    first, second, third = project.scenes
    media_dirs = [storage.resolve(path) for path in scene_dir_paths(project.id, first.id)]
    for media_dir in media_dirs:
        media_dir.mkdir(parents=True)
        (media_dir / "v1.bin").write_bytes(b"x")

    response = await api_client.delete(f"/scenes/{first.id}")

    assert response.status_code == 204
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert [scene["id"] for scene in project_body["scenes"]] == [str(second.id), str(third.id)]
    assert [scene["position"] for scene in project_body["scenes"]] == [0, 1]
    assert project_body["current_render"]["status"] == "draft"
    assert not any(media_dir.exists() for media_dir in media_dirs)


async def test_delete_scene_with_generating_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    add_audio(scene, ContentStatus.generating)
    await _save(db_session, project)

    assert (await api_client.delete(f"/scenes/{scene.id}")).status_code == 409


async def test_delete_scene_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project()
    project.current_render.status = ContentStatus.generating  # type: ignore[union-attr]
    await _save(db_session, project)

    assert (await api_client.delete(f"/scenes/{project.scenes[0].id}")).status_code == 409


async def test_delete_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.delete(f"/scenes/{MISSING_ID}")).status_code == 404


# --- Script approval ----------------------------------------------------------------------


async def test_approve_scene_script(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project()
    scene = add_scene(project, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/script/approve")

    assert response.status_code == 200
    assert response.json()["script_status"] == "approved"


async def test_approve_approved_scene_script_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    scene = add_scene(project)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/script/approve")

    assert response.status_code == 409
    assert details_of(response) == {"from": "approved", "to": "approved"}


async def test_approve_missing_scene_script_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/scenes/{MISSING_ID}/script/approve")).status_code == 404


# --- Image --------------------------------------------------------------------------------


async def test_regenerate_image_creates_a_new_version(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    old_image = add_image(scene, ContentStatus.approved)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/image/regenerate")

    assert response.status_code == 202
    job = response.json()
    assert job["job_type"] == "generate_image"
    assert job["payload"]["version"] == 2
    assert old_image.status is ContentStatus.draft and not old_image.is_current
    new_image = scene.current_image
    assert new_image is not None and new_image.version == 2
    assert new_image.status is ContentStatus.generating
    assert project.stage is ProjectStage.storyboard


async def test_regenerate_image_while_generating_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.generating)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/image/regenerate")).status_code == 409


async def test_regenerate_image_before_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    scene = add_scene(project)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/image/regenerate")).status_code == 409


async def test_regenerate_image_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project()
    project.current_render.status = ContentStatus.generating  # type: ignore[union-attr]
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{project.scenes[0].id}/image/regenerate")

    assert response.status_code == 409


async def test_regenerate_image_for_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/scenes/{MISSING_ID}/image/regenerate")).status_code == 404


async def test_approve_image(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/image/approve")

    assert response.status_code == 200
    assert response.json()["current_image"]["status"] == "approved"


async def test_approve_generating_image_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.generating)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/image/approve")).status_code == 409


async def test_approve_image_when_scene_has_none_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/image/approve")).status_code == 404


# --- Audio --------------------------------------------------------------------------------


async def test_regenerate_audio_creates_a_new_version(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved)
    add_audio(scene, ContentStatus.failed)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/audio/regenerate")

    assert response.status_code == 202
    assert response.json()["job_type"] == "generate_audio"
    audio = scene.current_audio
    assert audio is not None and audio.version == 2
    assert audio.status is ContentStatus.generating
    assert audio.prompt_snapshot == scene.narration


async def test_regenerate_audio_before_the_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.script)
    scene = add_scene(project)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/audio/regenerate")).status_code == 409


async def test_audio_can_be_made_while_the_storyboard_is_reviewed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/audio/regenerate")

    assert response.status_code == 202
    assert response.json()["job_type"] == "generate_audio"


async def test_regenerate_audio_for_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/scenes/{MISSING_ID}/audio/regenerate")).status_code == 404


async def test_approve_audio(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    add_audio(scene, ContentStatus.pending_approval)
    await _save(db_session, project)

    response = await api_client.post(f"/scenes/{scene.id}/audio/approve")

    assert response.status_code == 200
    assert response.json()["current_audio"]["status"] == "approved"


async def test_approve_draft_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    scene = add_scene(project)
    add_audio(scene, ContentStatus.draft)
    await _save(db_session, project)

    assert (await api_client.post(f"/scenes/{scene.id}/audio/approve")).status_code == 409


async def test_approve_audio_for_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/scenes/{MISSING_ID}/audio/approve")).status_code == 404


async def test_regenerate_with_an_instruction_edits_the_current_image(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    image = add_image(scene, ContentStatus.approved)
    image.file_path = "projects/p/images/s/v1.png"
    await _save(db_session, project)

    response = await api_client.post(
        f"/scenes/{scene.id}/image/regenerate", json={"instruction": "  make it night  "}
    )

    assert response.status_code == 202
    assert response.json()["payload"]["edit_of"] == str(image.id)
    await db_session.refresh(scene)
    edit = scene.current_image
    assert edit is not None and edit.version == 2
    assert edit.prompt_snapshot is not None
    assert "Edit the reference image: make it night" in edit.prompt_snapshot


async def test_an_edit_needs_a_finished_image_and_a_short_instruction(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    await _save(db_session, project)

    no_image = await api_client.post(
        f"/scenes/{scene.id}/image/regenerate", json={"instruction": "brighter"}
    )
    too_long = await api_client.post(
        f"/scenes/{scene.id}/image/regenerate", json={"instruction": "x" * 501}
    )

    assert no_image.status_code == 409
    assert too_long.status_code == 422
