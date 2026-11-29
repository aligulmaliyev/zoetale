import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.project import Project
from app.errors import InvalidTransitionError
from app.services.state_machine import advance_stage, earliest_incomplete_stage
from tests.factories import (
    add_audio,
    add_clip,
    add_image,
    add_scene,
    make_completed_project,
    make_project,
)

CS = ContentStatus


async def _persist(db_session: AsyncSession, project: Project) -> None:
    db_session.add(project)
    await db_session.flush()


def _assert_blocked(project: Project, stage: ProjectStage) -> None:
    with pytest.raises(InvalidTransitionError):
        advance_stage(project)
    assert project.stage is stage


async def test_script_gate_needs_scenes(db_session: AsyncSession) -> None:
    project = make_project()
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.script)


async def test_script_gate_needs_every_script_approved(db_session: AsyncSession) -> None:
    project = make_project()
    add_scene(project)
    pending_scene = add_scene(project, CS.pending_approval)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.script)

    pending_scene.script_status = CS.approved
    assert advance_stage(project) is ProjectStage.storyboard


async def test_storyboard_gate_needs_an_image_for_every_scene(db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.storyboard)
    add_image(add_scene(project), CS.approved)
    add_scene(project)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.storyboard)


async def test_storyboard_gate_needs_every_image_approved(db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.storyboard)
    add_image(add_scene(project), CS.approved)
    pending_image = add_image(add_scene(project), CS.pending_approval)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.storyboard)

    pending_image.status = CS.approved
    assert advance_stage(project) is ProjectStage.voiceover


async def test_storyboard_gate_only_counts_current_image(db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, CS.approved, version=1, is_current=False)
    add_image(scene, CS.pending_approval, version=2, is_current=True)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.storyboard)


async def test_voiceover_gate_needs_every_audio_approved(db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.voiceover)
    first_scene = add_scene(project)
    second_scene = add_scene(project)
    for scene in (first_scene, second_scene):
        add_image(scene, CS.approved)
    add_audio(first_scene, CS.approved)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.voiceover)

    add_audio(second_scene, CS.failed)
    _assert_blocked(project, ProjectStage.voiceover)

    second_scene.audio_assets[0].status = CS.approved
    assert advance_stage(project) is ProjectStage.animation


async def test_animation_gate_needs_approved_clips_of_the_current_images(
    db_session: AsyncSession,
) -> None:
    project = make_project(ProjectStage.animation)
    scene = add_scene(project)
    add_image(scene, CS.approved)
    add_audio(scene, CS.approved)
    clip = add_clip(scene, CS.pending_approval)
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.animation)

    clip.status = CS.approved
    clip.reference_snapshot = [{"type": "scene_image", "id": "an-older-image"}]
    _assert_blocked(project, ProjectStage.animation)

    assert scene.current_image is not None
    clip.reference_snapshot = [{"type": "scene_image", "id": str(scene.current_image.id)}]
    assert advance_stage(project) is ProjectStage.render


async def test_render_gate_needs_approved_render(db_session: AsyncSession) -> None:
    project = make_completed_project()
    project.stage = ProjectStage.render
    render = project.render_assets[0]
    render.status = CS.pending_approval
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.render)

    render.status = CS.approved
    assert advance_stage(project) is ProjectStage.completed


async def test_render_gate_without_render(db_session: AsyncSession) -> None:
    project = make_completed_project()
    project.stage = ProjectStage.render
    project.render_assets.clear()
    project.current_render = None
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.render)


async def test_completed_project_cannot_advance(db_session: AsyncSession) -> None:
    project = make_completed_project()
    await _persist(db_session, project)

    _assert_blocked(project, ProjectStage.completed)


async def test_gates_work_on_a_project_loaded_from_the_database(
    db_session: AsyncSession,
) -> None:
    project = make_completed_project(scene_count=3)
    await _persist(db_session, project)
    project_id = project.id
    db_session.expunge_all()

    loaded = await db_session.get(Project, project_id)

    assert loaded is not None
    assert len(loaded.scenes) == 3
    assert earliest_incomplete_stage(loaded) is ProjectStage.completed
