"""The repair of stored speech lengths (fix/mp3-duration): what it fixes, what it sends to
draft, and that completed or busy projects are left alone."""

import uuid

from app.db.enums import ContentStatus, ProjectStage, VideoProviderName
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.character import Character
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.audio_duration_repair import (
    ProjectRepairPlan,
    SkipReason,
    SpeechKind,
    SpeechMeasurement,
    apply_project_repair,
    plan_project_repair,
)
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.state_machine import DRIVING_AUDIO, InvalidationReason
from app.services.video_providers import VideoProviders
from tests.factories import (
    add_audio,
    add_cartoon_scene,
    add_character,
    add_clip,
    add_image,
    add_line,
    add_line_audio,
    add_render,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeVideoProvider

CS = ContentStatus
# Clips planned in whole seconds (no exact length): a clip of [8] covers up to
# 8000 x 1.15 = 9200 ms of scene, i.e. 8900 ms of speech (plus the 300 ms padding).
CONTEXT = ClipContext(
    video_providers=VideoProviders.only(
        FakeVideoProvider(video=b"", provider_name=VideoProviderName.placeholder)
    ),
    estimator=CostEstimator.free(),
    animation=AnimationSettings(max_slowdown=1.15),
    gaps=DialogueGaps(same_speaker_ms=350, speaker_change_ms=550),
)


def _audio(scene: Scene, stored_ms: int, *, version: int = 1, current: bool = True) -> AudioAsset:
    audio = add_audio(scene, CS.approved, version=version, is_current=current)
    audio.id = uuid.uuid4()
    audio.duration_ms = stored_ms
    return audio


def _measured(asset: AudioAsset | LineAudioAsset, scene: Scene, ms: int) -> SpeechMeasurement:
    kind = SpeechKind.audio if isinstance(asset, AudioAsset) else SpeechKind.line_audio
    return SpeechMeasurement(kind, asset.id, scene.id, asset.version, asset.duration_ms, ms)


def _narration_at_render() -> tuple[Project, Scene, Scene]:
    """Two approved scenes with 8 s clips and an approved render, at the Render stage."""
    project = make_project(ProjectStage.render)
    scenes = []
    for _ in range(2):
        scene = add_scene(project)
        scene.id = uuid.uuid4()
        add_image(scene, CS.approved)
        add_clip(scene, CS.approved, segment_seconds=[8], target_duration_ms=8000)
        scenes.append(scene)
    add_render(project, CS.approved)
    return project, scenes[0], scenes[1]


def _apply(
    project: Project, plan: ProjectRepairPlan, *assets: AudioAsset | LineAudioAsset
) -> list[tuple[str, InvalidationReason]]:
    invalidations = apply_project_repair(project, plan, {asset.id: asset for asset in assets})
    return [(item.item_type, item.reason) for item in invalidations]


def test_a_longer_speech_sends_the_clip_that_no_longer_covers_it_and_the_render_to_draft() -> None:
    project, first, second = _narration_at_render()
    long_audio = _audio(first, 7713)  # really 10130 ms (the Bulaq scene)
    short_audio = _audio(second, 3000)  # really 3500 ms: its 8 s clip still covers it

    plan = plan_project_repair(
        project,
        [_measured(long_audio, first, 10130), _measured(short_audio, second, 3500)],
        CONTEXT,
    )

    assert plan.skipped is None
    assert [fix.asset_id for fix in plan.fixes] == [long_audio.id, short_audio.id]
    assert plan.clip_scene_ids == {first.id}
    assert plan.is_render_invalidated
    changes = _apply(project, plan, long_audio, short_audio)
    assert (long_audio.duration_ms, short_audio.duration_ms) == (10130, 3500)
    assert ("render", InvalidationReason.audio_duration_changed) in changes
    assert ("clip", InvalidationReason.audio_duration_changed) in changes
    assert first.current_clip is not None and first.current_clip.status is CS.draft
    assert second.current_clip is not None and second.current_clip.status is CS.approved
    assert project.current_render is not None and project.current_render.status is CS.draft
    assert project.stage is ProjectStage.animation


def test_a_length_within_20_ms_is_left_as_it_is() -> None:
    project, first, _ = _narration_at_render()
    audio = _audio(first, 5000)

    plan = plan_project_repair(project, [_measured(audio, first, 5020)], CONTEXT)

    assert plan.fixes == ()
    assert _apply(project, plan, audio) == []
    assert audio.duration_ms == 5000
    assert project.current_render is not None and project.current_render.status is CS.approved


def test_an_old_version_is_fixed_without_sending_anything_to_draft() -> None:
    project, first, _ = _narration_at_render()
    old = _audio(first, 4000, version=1, current=False)
    current = _audio(first, 5000, version=2)

    plan = plan_project_repair(
        project, [_measured(old, first, 9900), _measured(current, first, 5000)], CONTEXT
    )

    assert [(fix.asset_id, fix.is_current) for fix in plan.fixes] == [(old.id, False)]
    assert _apply(project, plan, old, current) == []
    assert old.duration_ms == 9900
    assert project.current_render is not None and project.current_render.status is CS.approved
    assert project.stage is ProjectStage.render


def test_a_completed_project_is_reported_and_not_touched() -> None:
    project, first, _ = _narration_at_render()
    project.stage = ProjectStage.completed
    audio = _audio(first, 7713)

    plan = plan_project_repair(project, [_measured(audio, first, 10130)], CONTEXT)

    assert plan.skipped is SkipReason.completed
    assert [fix.asset_id for fix in plan.fixes] == [audio.id]
    assert (plan.clip_scene_ids, plan.is_render_invalidated) == (frozenset(), False)
    assert _apply(project, plan, audio) == []
    assert audio.duration_ms == 7713
    assert first.current_clip is not None and first.current_clip.status is CS.approved
    assert project.current_render is not None and project.current_render.status is CS.approved
    assert project.stage is ProjectStage.completed


def test_a_project_whose_render_is_generating_is_skipped_as_busy() -> None:
    project, first, _ = _narration_at_render()
    assert project.current_render is not None
    project.current_render.status = CS.generating
    audio = _audio(first, 7713)

    plan = plan_project_repair(project, [_measured(audio, first, 10130)], CONTEXT)

    assert plan.skipped is SkipReason.busy
    assert _apply(project, plan, audio) == []
    assert audio.duration_ms == 7713


def _episode_scene(project: Project, characters: list[Character]) -> Scene:
    scene = add_cartoon_scene(project, characters)
    scene.id = uuid.uuid4()
    add_image(scene, CS.approved)
    return scene


def _line_audio(scene: Scene, speaker: Character, stored_ms: int) -> LineAudioAsset:
    audio = add_line_audio(add_line(scene, speaker), CS.approved)
    audio.id = uuid.uuid4()
    audio.duration_ms = stored_ms
    return audio


def test_episode_lip_sync_clip_goes_to_draft_even_when_its_length_still_fits() -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    max_ = add_character(series, "Max", "Puck")
    episode = make_episode(series, [ada, max_], ProjectStage.render)
    talking = _episode_scene(episode, [ada])
    talking_line = _line_audio(talking, ada, 2000)  # really 2400: still within its 8 s clip
    lip_sync = add_clip(talking, CS.approved, segment_seconds=[8], target_duration_ms=8000)
    lip_sync.reference_snapshot = [
        *lip_sync.reference_snapshot,
        {"type": DRIVING_AUDIO, "id": str(talking_line.id)},
    ]
    plain = _episode_scene(episode, [ada, max_])
    first = _line_audio(plain, ada, 1500)  # really 1800
    second = _line_audio(plain, max_, 1500)  # 1800 + 550 + 1800 = 4150 ms: [8] still covers
    add_clip(plain, CS.approved, segment_seconds=[8], target_duration_ms=8000)
    add_render(episode, CS.approved)

    plan = plan_project_repair(
        episode,
        [
            _measured(talking_line, talking, 2400),
            _measured(first, plain, 1800),
            _measured(second, plain, 1800),
        ],
        CONTEXT,
    )

    assert plan.clip_scene_ids == {talking.id}
    assert plan.is_render_invalidated
    _apply(episode, plan, talking_line, first, second)
    assert lip_sync.status is CS.draft
    assert plain.current_clip is not None and plain.current_clip.status is CS.approved
    assert episode.stage is ProjectStage.animation


def test_lip_sync_clip_keeps_its_approval_for_decode_padding() -> None:
    # The dev data's Mimi episode: lines re-measured 24-51 ms off (a headerless MP3 decodes
    # about 60 ms long); its paid lip-sync clips are not made again for that.
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.render)
    scene = _episode_scene(episode, [ada])
    line = _line_audio(scene, ada, 1311)
    clip = add_clip(scene, CS.approved, segment_seconds=[8], target_duration_ms=7009)
    clip.reference_snapshot = [
        *clip.reference_snapshot,
        {"type": DRIVING_AUDIO, "id": str(line.id)},
    ]

    plan = plan_project_repair(episode, [_measured(line, scene, 1411)], CONTEXT)

    assert [fix.asset_id for fix in plan.fixes] == [line.id]
    assert plan.clip_scene_ids == frozenset()
    _apply(episode, plan, line)
    assert line.duration_ms == 1411
    assert clip.status is CS.approved
    assert episode.stage is ProjectStage.render


def test_episode_clip_that_no_longer_covers_the_dialogue_goes_to_draft() -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    max_ = add_character(series, "Max", "Puck")
    episode = make_episode(series, [ada, max_], ProjectStage.render)
    scene = _episode_scene(episode, [ada, max_])
    first = _line_audio(scene, ada, 3000)  # really 4200
    second = _line_audio(scene, max_, 3000)  # really 4200: 4200 + 550 + 4200 > 8900
    add_clip(scene, CS.approved, segment_seconds=[8], target_duration_ms=8000)
    add_render(episode, CS.approved)

    plan = plan_project_repair(
        episode, [_measured(first, scene, 4200), _measured(second, scene, 4200)], CONTEXT
    )

    assert plan.clip_scene_ids == {scene.id}
    _apply(episode, plan, first, second)
    assert scene.current_clip is not None and scene.current_clip.status is CS.draft
    assert (first.duration_ms, second.duration_ms) == (4200, 4200)


def test_a_completed_episode_is_frozen() -> None:
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.completed)
    scene = _episode_scene(episode, [ada])
    line = _line_audio(scene, ada, 3000)
    add_clip(scene, CS.approved, segment_seconds=[4], target_duration_ms=4000)
    add_render(episode, CS.approved)

    plan = plan_project_repair(episode, [_measured(line, scene, 6000)], CONTEXT)

    assert plan.skipped is SkipReason.completed
    assert _apply(episode, plan, line) == []
    assert line.duration_ms == 3000
    assert scene.current_clip is not None and scene.current_clip.status is CS.approved
    assert episode.stage is ProjectStage.completed
