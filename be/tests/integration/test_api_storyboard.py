"""API tests for image versions: history and restore (the job runner does not run here)."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.asset import ImageAsset
from app.db.models.project import Project
from app.db.models.scene import Scene
from tests.factories import add_image, add_render, add_scene, make_completed_project, make_project

MISSING_ID = uuid.uuid4()
CS = ContentStatus


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


def _add_finished_image(
    scene: Scene, status: ContentStatus, *, version: int, is_current: bool
) -> ImageAsset:
    image = add_image(scene, status, version=version, is_current=is_current)
    image.file_path = f"projects/p/images/{scene.id}/v{version}.png"
    return image


def _scene_with_history(project: Project, current_status: ContentStatus = CS.approved) -> Scene:
    """Versions 1 and 2 are older drafts with files; version 3 is current."""
    scene = add_scene(project)
    _add_finished_image(scene, CS.draft, version=1, is_current=False)
    _add_finished_image(scene, CS.draft, version=2, is_current=False)
    _add_finished_image(scene, current_status, version=3, is_current=True)
    return scene


# --- Project response carries only current versions ---------------------------------------


async def test_project_response_has_only_the_current_image(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    await _save(db_session, project)
    db_session.expunge_all()

    body = (await api_client.get(f"/projects/{project.id}")).json()

    (scene_body,) = body["scenes"]
    assert scene_body["id"] == str(scene.id)
    assert scene_body["current_image"]["version"] == 3
    assert "image_assets" not in scene_body


async def test_loading_a_project_never_selects_old_versions(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    _scene_with_history(project)
    await _save(db_session, project)
    db_session.expunge_all()
    statements: list[str] = []

    def record(_conn: Connection, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    connection = (await db_session.connection()).sync_connection
    assert connection is not None
    event.listen(connection, "before_cursor_execute", record)
    try:
        assert (await api_client.get(f"/projects/{project.id}")).status_code == 200
    finally:
        event.remove(connection, "before_cursor_execute", record)

    asset_queries = [sql for sql in statements if "image_assets" in sql]
    assert asset_queries, "the current image is loaded"
    # Every image query filters on is_current, so old versions never reach memory.
    assert all("AND image_assets.is_current" in sql for sql in asset_queries)


# --- Version history ----------------------------------------------------------------------


async def test_list_images_returns_every_version_newest_first(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    other_scene = add_scene(project)
    add_image(other_scene, CS.approved)
    await _save(db_session, project)

    response = await api_client.get(f"/scenes/{scene.id}/images")

    assert response.status_code == 200
    images = response.json()["images"]
    assert [image["version"] for image in images] == [3, 2, 1]
    assert [image["is_current"] for image in images] == [True, False, False]
    assert {image["scene_id"] for image in images} == {str(scene.id)}
    assert images[1]["file_url"].endswith("?v=2")


async def test_list_images_of_scene_without_images_is_empty(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    await _save(db_session, project)

    response = await api_client.get(f"/scenes/{scene.id}/images")

    assert response.status_code == 200
    assert response.json() == {"images": []}


async def test_list_images_of_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.get(f"/scenes/{MISSING_ID}/images")).status_code == 404


# --- Restore ------------------------------------------------------------------------------


def _restore_url(scene: Scene, image: ImageAsset | uuid.UUID) -> str:
    image_id = image if isinstance(image, uuid.UUID) else image.id
    return f"/scenes/{scene.id}/images/{image_id}/restore"


async def test_restore_makes_the_old_version_current_and_pending_approval(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project(scene_count=1)
    scene = project.scenes[0]
    previous = scene.current_image
    assert previous is not None
    previous.version = 2
    old = _add_finished_image(scene, CS.draft, version=1, is_current=False)
    await _save(db_session, project)

    response = await api_client.post(_restore_url(scene, old))

    assert response.status_code == 200
    body = response.json()
    assert body["scene"]["current_image"]["id"] == str(old.id)
    assert body["scene"]["current_image"]["status"] == "pending_approval"
    assert body["scene"]["current_image"]["file_url"].endswith("?v=1")
    reasons = {(item["item_type"], item["reason"]) for item in body["invalidations"]}
    assert reasons == {
        ("render", "image_changed"),
        ("clip", "image_changed"),
        ("project_stage", "upstream_incomplete"),
    }
    assert previous.status is CS.draft and not previous.is_current
    project_body = (await api_client.get(f"/projects/{project.id}")).json()
    assert project_body["stage"] == "storyboard"
    assert project_body["current_render"]["status"] == "draft"
    versions = (await api_client.get(f"/scenes/{scene.id}/images")).json()["images"]
    assert [(image["version"], image["is_current"]) for image in versions] == [
        (2, False),
        (1, True),
    ]


@pytest.mark.parametrize("current_status", [CS.pending_approval, CS.draft, CS.failed])
async def test_restore_replaces_a_current_image_in_any_finished_status(
    api_client: AsyncClient, db_session: AsyncSession, current_status: ContentStatus
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project, current_status)
    old = next(image for image in scene.image_assets if image.version == 1)
    previous = scene.current_image
    await _save(db_session, project)

    response = await api_client.post(_restore_url(scene, old))

    assert response.status_code == 200
    assert response.json()["scene"]["current_image"]["version"] == 1
    expected = CS.failed if current_status is CS.failed else CS.draft
    assert previous is not None and previous.status is expected and not previous.is_current


async def test_restore_the_current_version_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    await _save(db_session, project)
    assert scene.current_image is not None

    response = await api_client.post(_restore_url(scene, scene.current_image))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_transition"


async def test_restore_a_version_without_file_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    failed = add_image(scene, CS.failed, version=4, is_current=False)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, failed))).status_code == 409


async def test_restore_while_the_current_image_is_generating_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project, CS.generating)
    old = next(image for image in scene.image_assets if image.version == 1)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, old))).status_code == 409
    assert old.status is CS.draft and not old.is_current


async def test_restore_while_rendering_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.render)
    scene = _scene_with_history(project)
    add_render(project, CS.generating)
    old = next(image for image in scene.image_assets if image.version == 1)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, old))).status_code == 409


async def test_restore_before_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.script)
    scene = _scene_with_history(project)
    old = next(image for image in scene.image_assets if image.version == 1)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, old))).status_code == 409


async def test_restore_with_unapproved_script_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    scene.script_status = CS.pending_approval
    old = next(image for image in scene.image_assets if image.version == 1)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, old))).status_code == 409


async def test_restore_a_version_of_another_scene_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    other_scene = _scene_with_history(project)
    other_old = next(image for image in other_scene.image_assets if image.version == 1)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, other_old))).status_code == 404


async def test_restore_a_missing_version_is_404(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = _scene_with_history(project)
    await _save(db_session, project)

    assert (await api_client.post(_restore_url(scene, MISSING_ID))).status_code == 404
