"""Series and episode rules of the state machine (§5): stages and gates, frozen completed
episodes, invalidation of lines, characters, design views, and voices across episodes in
progress, and reopening. In-memory graphs, no database."""

import uuid

import pytest

from app.db.enums import TURNAROUND_VIEWS, CharacterView, ContentStatus, ProjectStage
from app.db.models.character import Character
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import InvalidTransitionError
from app.services.episode_service import stale_since_completed
from app.services.state_machine import (
    STAGE_ORDER,
    Invalidation,
    InvalidationReason,
    SeriesScope,
    advance_stage,
    apply_character_edit,
    apply_line_edit,
    apply_lines_changed,
    apply_reopen,
    apply_series_voice_change,
    apply_voice_change,
    check_character_design_can_change,
    check_scenes_can_change,
    earliest_incomplete_stage,
    lines_of_character,
    set_asset_status,
    stage_order,
)
from tests.factories import (
    add_audio,
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    add_line_audio,
    add_render,
    add_scene,
    make_completed_episode,
    make_episode,
    make_project,
    make_series,
)


def _kinds(invalidations: list[Invalidation]) -> list[tuple[str, InvalidationReason]]:
    return [(item.item_type, item.reason) for item in invalidations]


def _episode_in_progress() -> tuple[Series, Project, Character, Character]:
    """Like `make_completed_episode`, but the render awaits approval (stage `render`)."""
    series, project, ada, max_ = make_completed_episode()
    project.stage = ProjectStage.render
    project.current_render.status = ContentStatus.pending_approval  # type: ignore[union-attr]
    return series, project, ada, max_


def _design(character: Character, view: CharacterView) -> ContentStatus:
    design = character.current_design(view)
    assert design is not None
    return design.status


# --- Stages, gates, frozen episodes -------------------------------------------------------


def test_episodes_and_narration_projects_share_the_stage_order() -> None:
    series = make_series()
    episode = make_episode(series, [add_character(series, "Ada")])

    assert stage_order(make_project()) == STAGE_ORDER == stage_order(episode)
    assert "characters" not in [stage.value for stage in STAGE_ORDER]


def test_episode_script_gate_needs_lines_in_every_scene() -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    project = make_episode(series, [ada])
    scene = add_cartoon_scene(project, [ada])

    assert earliest_incomplete_stage(project) is ProjectStage.script
    add_line(scene, ada)
    assert earliest_incomplete_stage(project) is ProjectStage.storyboard
    assert advance_stage(project) is ProjectStage.storyboard


def test_episode_voiceover_gate_needs_every_line_audio_approved() -> None:
    _, project, _, _ = _episode_in_progress()
    project.scenes[1].lines[0].current_audio.status = ContentStatus.pending_approval  # type: ignore[union-attr]

    assert earliest_incomplete_stage(project) is ProjectStage.voiceover


def test_a_completed_episode_is_frozen() -> None:
    _, project, _, _ = make_completed_episode()
    scene = project.scenes[0]

    with pytest.raises(InvalidTransitionError, match="reopen"):
        check_scenes_can_change(project)
    with pytest.raises(InvalidTransitionError, match="reopen"):
        apply_lines_changed(project, scene)
    assert scene.script_status is ContentStatus.approved


def test_a_completed_narration_project_is_not_frozen() -> None:
    project = make_project(ProjectStage.completed)
    add_scene(project)

    check_scenes_can_change(project)


# --- Lines --------------------------------------------------------------------------------


def test_line_text_edit_sends_script_to_review_and_audio_to_draft() -> None:
    _, project, _, _ = _episode_in_progress()
    scene = project.scenes[1]
    line = scene.lines[0]

    invalidations = apply_line_edit(
        project, scene, line, is_text_changed=True, is_speaker_changed=False, is_style_changed=False
    )

    assert scene.script_status is ContentStatus.pending_approval
    assert line.current_audio.status is ContentStatus.draft  # type: ignore[union-attr]
    assert project.current_render.status is ContentStatus.draft  # type: ignore[union-attr]
    assert project.stage is ProjectStage.script
    assert _kinds(invalidations)[:2] == [
        ("scene_script", InvalidationReason.line_edited),
        ("line_audio", InvalidationReason.line_edited),
    ]


def test_line_style_edit_keeps_the_script_approved() -> None:
    _, project, _, _ = _episode_in_progress()
    scene = project.scenes[0]
    line = scene.lines[1]

    invalidations = apply_line_edit(
        project, scene, line, is_text_changed=False, is_speaker_changed=False, is_style_changed=True
    )

    assert scene.script_status is ContentStatus.approved
    assert line.current_audio.status is ContentStatus.draft  # type: ignore[union-attr]
    assert project.stage is ProjectStage.voiceover
    assert ("line_audio", InvalidationReason.line_style_edited) in _kinds(invalidations)


def test_line_edit_while_its_audio_generates_is_rejected() -> None:
    _, project, _, _ = _episode_in_progress()
    scene = project.scenes[0]
    line = scene.lines[0]
    line.current_audio.status = ContentStatus.generating  # type: ignore[union-attr]

    with pytest.raises(InvalidTransitionError):
        apply_line_edit(
            project,
            scene,
            line,
            is_text_changed=True,
            is_speaker_changed=False,
            is_style_changed=False,
        )
    assert scene.script_status is ContentStatus.approved


def test_adding_or_moving_lines_sends_script_to_review_and_render_to_draft() -> None:
    _, project, _, _ = _episode_in_progress()
    scene = project.scenes[0]

    invalidations = apply_lines_changed(project, scene)

    assert scene.script_status is ContentStatus.pending_approval
    assert _kinds(invalidations)[:2] == [
        ("scene_script", InvalidationReason.lines_changed),
        ("render", InvalidationReason.lines_changed),
    ]
    assert project.stage is ProjectStage.script


# --- Voices -------------------------------------------------------------------------------


def test_voice_change_invalidates_only_the_given_audio() -> None:
    _, project, _, _ = _episode_in_progress()
    narrator_line = lines_of_character(project, None)[0]

    invalidations = apply_voice_change(project, [narrator_line.current_audio])

    assert narrator_line.current_audio.status is ContentStatus.draft  # type: ignore[union-attr]
    others = [line for scene in project.scenes for line in scene.lines if line is not narrator_line]
    assert all(line.current_audio.status is ContentStatus.approved for line in others)  # type: ignore[union-attr]
    assert ("line_audio", InvalidationReason.voice_changed) in _kinds(invalidations)
    assert project.stage is ProjectStage.voiceover


def test_narration_voice_change_invalidates_scene_audio() -> None:
    project = make_project(ProjectStage.completed)
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved)
    audio = add_audio(scene, ContentStatus.approved)
    add_render(project, ContentStatus.approved)

    invalidations = apply_voice_change(project, [audio])

    assert audio.status is ContentStatus.draft
    assert _kinds(invalidations)[0] == ("audio", InvalidationReason.voice_changed)
    assert project.stage is ProjectStage.voiceover


def test_series_voice_change_checks_every_episode_before_changing_any() -> None:
    series, first, _, _ = _episode_in_progress()
    _, second, _, _ = _episode_in_progress()
    second.series = series
    narrator_audio = {
        episode.id: [line.current_audio for line in lines_of_character(episode, None)]
        for episode in (first, second)
    }
    second_audio = narrator_audio[second.id][0]
    assert second_audio is not None
    second_audio.status = ContentStatus.generating

    with pytest.raises(InvalidTransitionError):
        apply_series_voice_change(SeriesScope(series, [first, second]), narrator_audio)
    assert all(audio.status is ContentStatus.approved for audio in narrator_audio[first.id])  # type: ignore[union-attr]


def test_series_voice_change_tags_invalidations_with_their_episode() -> None:
    series, project, _, _ = _episode_in_progress()
    audio = [line.current_audio for line in lines_of_character(project, None)]

    invalidations = apply_series_voice_change(SeriesScope(series, [project]), {project.id: audio})

    assert invalidations
    assert {item.project_id for item in invalidations} == {str(project.id)}


# --- Characters ---------------------------------------------------------------------------


def test_character_voice_change_invalidates_all_its_lines_in_episodes_in_progress() -> None:
    series, project, ada, max_ = _episode_in_progress()

    invalidations = apply_character_edit(
        SeriesScope(series, [project]),
        ada,
        is_visual_changed=False,
        is_voice_changed=True,
        is_name_changed=False,
    )

    for line in lines_of_character(project, ada.id):
        assert line.current_audio.status is ContentStatus.draft  # type: ignore[union-attr]
    for line in lines_of_character(project, max_.id) + lines_of_character(project, None):
        assert line.current_audio.status is ContentStatus.approved  # type: ignore[union-attr]
    assert _design(ada, CharacterView.main) is ContentStatus.approved
    assert all(item.project_id == str(project.id) for item in invalidations)


def test_character_look_change_invalidates_its_designs_and_its_scenes() -> None:
    series, project, ada, max_ = _episode_in_progress()
    only_max = add_cartoon_scene(project, [max_])
    add_image(only_max, ContentStatus.approved)
    add_line_audio(add_line(only_max, max_), ContentStatus.approved)

    invalidations = apply_character_edit(
        SeriesScope(series, [project]),
        ada,
        is_visual_changed=True,
        is_voice_changed=False,
        is_name_changed=False,
    )

    assert all(_design(ada, view) is ContentStatus.draft for view in CharacterView)
    assert all(_design(max_, view) is ContentStatus.approved for view in CharacterView)
    assert [scene.current_image.status for scene in project.scenes] == [  # type: ignore[union-attr]
        ContentStatus.draft,
        ContentStatus.draft,
        ContentStatus.approved,
    ]
    assert project.stage is ProjectStage.storyboard
    kinds = _kinds(invalidations)
    assert ("image", InvalidationReason.character_visual_edited) in kinds
    assert ("character_design", InvalidationReason.character_visual_edited) in kinds
    assert ("character_design", InvalidationReason.character_design_changed) in kinds


def test_character_rename_invalidates_only_the_render() -> None:
    series, project, ada, _ = _episode_in_progress()

    invalidations = apply_character_edit(
        SeriesScope(series, [project]),
        ada,
        is_visual_changed=False,
        is_voice_changed=False,
        is_name_changed=True,
    )

    assert _kinds(invalidations) == [("render", InvalidationReason.character_renamed)]
    assert project.stage is ProjectStage.render


def test_character_edit_while_a_scene_image_generates_is_rejected() -> None:
    series, project, ada, _ = _episode_in_progress()
    project.scenes[0].current_image.status = ContentStatus.generating  # type: ignore[union-attr]

    with pytest.raises(InvalidTransitionError):
        apply_character_edit(
            SeriesScope(series, [project]),
            ada,
            is_visual_changed=True,
            is_voice_changed=False,
            is_name_changed=False,
        )
    assert _design(ada, CharacterView.main) is ContentStatus.approved


def test_character_edit_leaves_episodes_without_it_alone() -> None:
    series, project, ada, _ = _episode_in_progress()
    outsider = add_character(series, "Zed")

    invalidations = apply_character_edit(
        SeriesScope(series, [project]),
        outsider,
        is_visual_changed=True,
        is_voice_changed=True,
        is_name_changed=True,
    )

    assert _kinds(invalidations) == [
        ("character_design", InvalidationReason.character_visual_edited),
        ("character_design", InvalidationReason.character_design_changed),
        ("character_design", InvalidationReason.character_design_changed),
        ("character_design", InvalidationReason.character_design_changed),
    ]
    assert project.stage is ProjectStage.render
    assert _design(ada, CharacterView.main) is ContentStatus.approved


# --- Design views -------------------------------------------------------------------------


def test_main_design_leaving_approved_takes_the_turnaround_and_the_scenes() -> None:
    series, project, ada, _ = _episode_in_progress()
    main = ada.current_design(CharacterView.main)
    assert main is not None

    invalidations = set_asset_status(SeriesScope(series, [project]), main, ContentStatus.draft)

    assert all(_design(ada, view) is ContentStatus.draft for view in TURNAROUND_VIEWS)
    assert all(scene.current_image.status is ContentStatus.draft for scene in project.scenes)  # type: ignore[union-attr]
    assert ("image", InvalidationReason.character_design_changed) in _kinds(invalidations)
    assert project.stage is ProjectStage.storyboard


def test_turnaround_view_leaving_approved_takes_only_the_scenes() -> None:
    series, project, ada, _ = _episode_in_progress()
    side = ada.current_design(CharacterView.side)
    assert side is not None

    invalidations = set_asset_status(SeriesScope(series, [project]), side, ContentStatus.draft)

    assert _design(ada, CharacterView.main) is ContentStatus.approved
    assert _design(ada, CharacterView.back) is ContentStatus.approved
    assert all(scene.current_image.status is ContentStatus.draft for scene in project.scenes)  # type: ignore[union-attr]
    assert all(item.project_id == str(project.id) for item in invalidations)


def test_pending_design_going_to_draft_leaves_everything_alone() -> None:
    series = make_series()
    ada = add_character(series, "Ada", design_status=ContentStatus.pending_approval)
    project = make_episode(series, [ada], ProjectStage.storyboard)
    scene = add_cartoon_scene(project, [ada])
    add_line(scene, ada)
    image = add_image(scene, ContentStatus.approved)
    main = ada.current_design(CharacterView.main)
    assert main is not None

    set_asset_status(SeriesScope(series, [project]), main, ContentStatus.draft)

    assert image.status is ContentStatus.approved
    assert _design(ada, CharacterView.side) is ContentStatus.pending_approval


def test_design_changes_wait_for_generating_images_and_renders() -> None:
    series, project, ada, _ = _episode_in_progress()
    scope = SeriesScope(series, [project])
    back = ada.current_design(CharacterView.back)
    assert back is not None

    back.status = ContentStatus.generating
    with pytest.raises(InvalidTransitionError):
        check_character_design_can_change(scope, ada, CharacterView.main)
    check_character_design_can_change(scope, ada, CharacterView.side)

    back.status = ContentStatus.approved
    project.current_render.status = ContentStatus.generating  # type: ignore[union-attr]
    with pytest.raises(InvalidTransitionError):
        check_character_design_can_change(scope, ada, CharacterView.side)


def test_design_status_needs_a_series_scope() -> None:
    _, project, ada, _ = _episode_in_progress()
    main = ada.current_design(CharacterView.main)
    assert main is not None

    with pytest.raises(TypeError):
        set_asset_status(project, main, ContentStatus.draft)


# --- Reopen -------------------------------------------------------------------------------


def test_reopen_invalidates_the_stale_assets_and_the_render() -> None:
    _, project, _, _ = make_completed_episode()
    image = project.scenes[1].current_image
    audio = project.scenes[0].lines[0].current_audio
    assert image is not None and audio is not None

    invalidations = apply_reopen(project, [image, audio])

    assert image.status is ContentStatus.draft
    assert audio.status is ContentStatus.draft
    assert project.current_render.status is ContentStatus.draft  # type: ignore[union-attr]
    assert project.stage is ProjectStage.storyboard
    assert ("image", InvalidationReason.changed_since_completed) in _kinds(invalidations)
    assert ("line_audio", InvalidationReason.changed_since_completed) in _kinds(invalidations)


def test_reopen_with_nothing_stale_goes_back_to_render() -> None:
    _, project, _, _ = make_completed_episode()

    invalidations = apply_reopen(project, [])

    assert project.stage is ProjectStage.render
    assert _kinds(invalidations) == [
        ("render", InvalidationReason.changed_since_completed),
        ("project_stage", InvalidationReason.upstream_incomplete),
    ]


def test_reopen_needs_a_completed_episode() -> None:
    _, project, _, _ = _episode_in_progress()

    with pytest.raises(InvalidTransitionError):
        apply_reopen(project, [])


def test_reopen_finds_clips_made_from_another_image() -> None:
    _, project, _, _ = make_completed_episode()
    kept, moved = (scene.current_clip for scene in project.scenes)
    assert kept is not None and moved is not None
    moved.reference_snapshot = [{"type": "scene_image", "id": str(uuid.uuid4())}]
    for scene in project.scenes:
        assert scene.current_image is not None
        scene.current_image.reference_snapshot = []

    stale = stale_since_completed(project)

    assert moved in stale
    assert kept not in stale

    invalidations = apply_reopen(project, [moved])

    assert moved.status is ContentStatus.draft
    assert project.stage is ProjectStage.animation
    assert ("clip", InvalidationReason.changed_since_completed) in _kinds(invalidations)
