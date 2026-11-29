"""API tests for queueing audio, incl. `include_existing` (the job runner does not run here)."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.asset import AudioAsset
from app.db.models.job import Job
from app.db.models.project import Project
from tests.factories import add_audio, add_image, add_render, add_scene, make_project

CS = ContentStatus


async def _save(db_session: AsyncSession, project: Project) -> Project:
    db_session.add(project)
    await db_session.flush()
    return project


def _voiceover_project(*audio_statuses: ContentStatus | None) -> Project:
    """One scene per status (None = no audio); scripts and images approved."""
    project = make_project(ProjectStage.voiceover)
    for status in audio_statuses:
        scene = add_scene(project)
        add_image(scene, CS.approved)
        if status is not None:
            add_audio(scene, status)
    return project


async def _job_count(db_session: AsyncSession) -> int:
    return (await db_session.execute(select(func.count()).select_from(Job))).scalar_one()


async def test_generate_queues_only_scenes_lacking_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiceover_project(CS.approved, None, CS.failed, CS.draft))

    response = await api_client.post(f"/projects/{project.id}/audio/generate")

    assert response.status_code == 202
    assert len(response.json()["jobs"]) == 3


async def test_generate_with_nothing_lacking_audio_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiceover_project(CS.approved, CS.pending_approval))

    response = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": False}
    )

    assert response.status_code == 409


async def test_include_existing_queues_a_new_version_for_every_scene(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(
        db_session, _voiceover_project(CS.approved, CS.pending_approval, None, CS.failed)
    )
    project_id = project.id
    db_session.expunge_all()

    response = await api_client.post(
        f"/projects/{project_id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 202
    assert len(response.json()["jobs"]) == 4
    body = (await api_client.get(f"/projects/{project_id}")).json()
    assert [scene["current_audio"]["status"] for scene in body["scenes"]] == ["generating"] * 4
    assert [scene["current_audio"]["version"] for scene in body["scenes"]] == [2, 2, 1, 2]
    # Approved audio became stale, so the project is back at the voiceover stage at most.
    assert body["stage"] == "voiceover"
    old_versions = (
        await db_session.execute(select(AudioAsset).where(AudioAsset.is_current.is_(False)))
    ).scalars()
    assert sorted(audio.status for audio in old_versions) == sorted([CS.draft, CS.draft, CS.failed])


async def test_include_existing_moves_a_later_stage_back_to_voiceover(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _voiceover_project(CS.approved, CS.approved)
    project.stage = ProjectStage.render
    add_render(project, CS.approved)
    await _save(db_session, project)
    project_id = project.id
    db_session.expunge_all()

    response = await api_client.post(
        f"/projects/{project_id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 202
    body = (await api_client.get(f"/projects/{project_id}")).json()
    assert body["stage"] == "voiceover"
    assert body["current_render"]["status"] == "draft"


async def test_include_existing_while_audio_is_generating_is_409_and_queues_nothing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _save(db_session, _voiceover_project(CS.approved, CS.generating))
    generating_scene_id = str(project.scenes[1].id)
    jobs_before = await _job_count(db_session)

    response = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "invalid_transition"
    assert error["details"]["scene_ids"] == [generating_scene_id]
    assert await _job_count(db_session) == jobs_before


async def test_include_existing_while_the_render_is_generating_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _voiceover_project(CS.approved, CS.approved)
    project.stage = ProjectStage.render
    add_render(project, CS.generating)
    await _save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 409


async def test_include_existing_before_the_storyboard_stage_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = _voiceover_project(CS.approved)
    project.stage = ProjectStage.script
    await _save(db_session, project)

    response = await api_client.post(
        f"/projects/{project.id}/audio/generate", json={"include_existing": True}
    )

    assert response.status_code == 409
