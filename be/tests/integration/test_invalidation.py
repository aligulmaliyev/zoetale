import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.project import Project
from app.errors import InvalidTransitionError
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    apply_scene_edit,
    apply_scenes_changed,
    check_scenes_can_change,
    set_asset_status,
    set_script_status,
)
from tests.factories import add_clip, add_image, add_scene, make_completed_project, make_project

CS = ContentStatus
Reason = InvalidationReason


async def _completed_project(db_session: AsyncSession) -> Project:
    project = make_completed_project()
    db_session.add(project)
    await db_session.flush()
    return project


def _kinds(invalidations: list[Invalidation]) -> set[tuple[str, Reason]]:
    return {(item.item_type, item.reason) for item in invalidations}


async def test_narration_edit_invalidates_script_audio_and_render(
    db_session: AsyncSession,
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    audio, image, render = scene.current_audio, scene.current_image, project.current_render
    assert audio is not None and image is not None and render is not None

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=True, is_image_prompt_changed=False
    )
    await db_session.flush()

    assert scene.script_status is CS.pending_approval
    assert audio.status is CS.draft
    assert image.status is CS.approved
    assert render.status is CS.draft
    assert project.stage is ProjectStage.script
    assert _kinds(invalidations) == {
        ("scene_script", Reason.narration_edited),
        ("audio", Reason.narration_edited),
        ("render", Reason.audio_changed),
        ("project_stage", Reason.upstream_incomplete),
    }


async def test_image_prompt_edit_invalidates_only_image_and_render(
    db_session: AsyncSession,
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[1]
    audio, image, render = scene.current_audio, scene.current_image, project.current_render
    assert audio is not None and image is not None and render is not None

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=False, is_image_prompt_changed=True
    )
    await db_session.flush()

    assert scene.script_status is CS.approved
    assert image.status is CS.draft
    assert audio.status is CS.approved
    assert render.status is CS.draft
    assert project.stage is ProjectStage.storyboard
    assert _kinds(invalidations) == {
        ("image", Reason.image_prompt_edited),
        ("render", Reason.image_changed),
        ("clip", Reason.image_changed),
        ("project_stage", Reason.upstream_incomplete),
    }
    assert scene.current_clip is not None and scene.current_clip.status is CS.draft


async def test_image_prompt_edit_without_image_changes_nothing(
    db_session: AsyncSession,
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    db_session.add(project)
    await db_session.flush()

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=False, is_image_prompt_changed=True
    )

    assert invalidations == []
    assert scene.script_status is CS.approved
    assert project.stage is ProjectStage.storyboard


async def test_editing_narration_and_image_prompt_together(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    audio, image = scene.current_audio, scene.current_image
    assert audio is not None and image is not None

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=True, is_image_prompt_changed=True
    )

    assert scene.script_status is CS.pending_approval
    assert audio.status is CS.draft and image.status is CS.draft
    assert project.stage is ProjectStage.script
    assert {
        ("scene_script", Reason.narration_edited),
        ("audio", Reason.narration_edited),
        ("image", Reason.image_prompt_edited),
    } <= _kinds(invalidations)


async def test_editing_a_pending_script_keeps_it_pending(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    scene.script_status = CS.pending_approval
    project.stage = ProjectStage.script

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=True, is_image_prompt_changed=False
    )

    assert scene.script_status is CS.pending_approval
    assert ("scene_script", Reason.narration_edited) not in _kinds(invalidations)


@pytest.mark.parametrize(
    ("is_narration_changed", "generating_asset"),
    [(True, "audio"), (False, "image")],
)
async def test_edit_is_rejected_while_affected_asset_is_generating(
    db_session: AsyncSession, is_narration_changed: bool, generating_asset: str
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    asset = scene.current_audio if generating_asset == "audio" else scene.current_image
    assert asset is not None
    asset.status = CS.generating

    with pytest.raises(InvalidTransitionError):
        apply_scene_edit(
            project,
            scene,
            is_narration_changed=is_narration_changed,
            is_image_prompt_changed=not is_narration_changed,
        )

    assert scene.script_status is CS.approved
    assert project.stage is ProjectStage.completed


async def test_narration_edit_is_allowed_while_image_is_generating(
    db_session: AsyncSession,
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    assert scene.current_image is not None
    scene.current_image.status = CS.generating

    apply_scene_edit(project, scene, is_narration_changed=True, is_image_prompt_changed=False)

    assert scene.current_image.status is CS.generating
    assert scene.script_status is CS.pending_approval


@pytest.mark.parametrize("status", [CS.draft, CS.failed])
async def test_edit_leaves_draft_and_failed_assets_alone(
    db_session: AsyncSession, status: ContentStatus
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    assert scene.current_audio is not None
    scene.current_audio.status = status

    invalidations = apply_scene_edit(
        project, scene, is_narration_changed=True, is_image_prompt_changed=False
    )

    assert scene.current_audio.status is status
    assert "audio" not in {item.item_type for item in invalidations}


async def test_no_change_means_no_invalidation(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)

    invalidations = apply_scene_edit(
        project, project.scenes[0], is_narration_changed=False, is_image_prompt_changed=False
    )

    assert invalidations == []
    assert project.stage is ProjectStage.completed


async def test_reordering_scenes_invalidates_render(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    first, second = project.scenes
    first.position, second.position = second.position, first.position
    await db_session.flush()

    invalidations = apply_scenes_changed(project)

    assert project.current_render is not None
    assert project.current_render.status is CS.draft
    assert project.stage is ProjectStage.render
    assert _kinds(invalidations) == {
        ("render", Reason.scenes_changed),
        ("project_stage", Reason.upstream_incomplete),
    }


async def test_adding_a_scene_moves_stage_back_to_script(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    add_scene(project, CS.pending_approval)
    await db_session.flush()

    apply_scenes_changed(project)

    assert project.current_render is not None
    assert project.current_render.status is CS.draft
    assert project.stage is ProjectStage.script


async def test_deleting_a_scene_invalidates_render(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    await db_session.delete(project.scenes[1])
    project.scenes.pop(1)
    await db_session.flush()

    apply_scenes_changed(project)

    assert project.current_render is not None
    assert project.current_render.status is CS.draft
    assert project.stage is ProjectStage.render


@pytest.mark.parametrize(
    ("asset_type", "target", "expected_stage"),
    [
        ("image", CS.generating, ProjectStage.storyboard),
        ("image", CS.draft, ProjectStage.storyboard),
        ("audio", CS.generating, ProjectStage.voiceover),
        ("audio", CS.draft, ProjectStage.voiceover),
    ],
)
async def test_asset_leaving_approved_invalidates_render(
    db_session: AsyncSession,
    asset_type: str,
    target: ContentStatus,
    expected_stage: ProjectStage,
) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    asset = scene.current_image if asset_type == "image" else scene.current_audio
    assert asset is not None

    invalidations = set_asset_status(project, asset, target)
    await db_session.flush()

    assert asset.status is target
    assert project.current_render is not None
    assert project.current_render.status is CS.draft
    assert project.stage is expected_stage
    assert "render" in {item.item_type for item in invalidations}


async def test_non_current_asset_does_not_invalidate_render(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    scene = project.scenes[0]
    assert scene.current_image is not None
    scene.current_image.is_current = False
    await db_session.flush()
    old_image = scene.image_assets[0]
    add_image(scene, CS.approved, version=2)
    assert scene.current_clip is not None
    scene.current_clip.is_current = False
    await db_session.flush()
    add_clip(scene, CS.approved, version=2)
    await db_session.flush()

    set_asset_status(project, old_image, CS.draft)

    assert project.current_render is not None
    assert project.current_render.status is CS.approved
    assert project.stage is ProjectStage.completed


async def _project_with_generating_render(db_session: AsyncSession) -> Project:
    project = await _completed_project(db_session)
    assert project.current_render is not None
    project.current_render.status = CS.generating
    project.stage = ProjectStage.render
    return project


@pytest.mark.parametrize(
    ("is_narration_changed", "is_image_prompt_changed"),
    [(True, False), (False, True), (True, True)],
)
async def test_scene_edit_is_rejected_while_render_is_generating(
    db_session: AsyncSession, is_narration_changed: bool, is_image_prompt_changed: bool
) -> None:
    project = await _project_with_generating_render(db_session)
    scene = project.scenes[0]

    with pytest.raises(InvalidTransitionError):
        apply_scene_edit(
            project,
            scene,
            is_narration_changed=is_narration_changed,
            is_image_prompt_changed=is_image_prompt_changed,
        )

    assert scene.script_status is CS.approved
    assert scene.current_image is not None and scene.current_image.status is CS.approved
    assert scene.current_audio is not None and scene.current_audio.status is CS.approved
    assert project.current_render is not None
    assert project.current_render.status is CS.generating
    assert project.stage is ProjectStage.render


async def test_scene_changes_are_rejected_while_render_is_generating(
    db_session: AsyncSession,
) -> None:
    project = await _project_with_generating_render(db_session)

    with pytest.raises(InvalidTransitionError):
        check_scenes_can_change(project)


async def test_apply_scenes_changed_rejects_while_render_is_generating(
    db_session: AsyncSession,
) -> None:
    project = await _project_with_generating_render(db_session)
    add_scene(project, CS.pending_approval)

    with pytest.raises(InvalidTransitionError):
        apply_scenes_changed(project)

    assert project.current_render is not None
    assert project.current_render.status is CS.generating
    assert project.stage is ProjectStage.render


@pytest.mark.parametrize("render_status", [CS.draft, CS.pending_approval, CS.approved, CS.failed])
async def test_scene_changes_are_allowed_when_render_is_not_generating(
    db_session: AsyncSession, render_status: ContentStatus
) -> None:
    project = await _completed_project(db_session)
    assert project.current_render is not None
    project.current_render.status = render_status

    check_scenes_can_change(project)
    apply_scenes_changed(project)


async def test_scene_changes_are_allowed_without_a_render(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    project.render_assets.clear()
    project.current_render = None
    await db_session.flush()

    check_scenes_can_change(project)
    apply_scene_edit(
        project, project.scenes[0], is_narration_changed=True, is_image_prompt_changed=False
    )


async def test_leaving_approved_script_moves_stage_back(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)

    set_script_status(project, project.scenes[0], CS.draft)

    assert project.stage is ProjectStage.script


async def test_approving_does_not_advance_stage(db_session: AsyncSession) -> None:
    project = await _completed_project(db_session)
    project.stage = ProjectStage.storyboard
    image = project.scenes[0].current_image
    assert image is not None
    image.status = CS.pending_approval

    set_asset_status(project, image, CS.approved)

    assert project.stage is ProjectStage.storyboard
