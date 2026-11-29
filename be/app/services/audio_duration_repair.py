"""Repair of stored speech lengths (fix/mp3-duration).

Until the fix, every Gemini TTS MP3 was written without its length header and its
`duration_ms` was ffprobe's guess from the first frame's bitrate, seconds off for speech; the
render cut each scene's speech to it. `scripts/repair_audio_durations.py` measures every stored
speech file by decoding it; this module plans what the measured lengths change (pure, no I/O)
and applies the plan through the state machine.

In a project in progress:
- every audio version (scene audio, line audio) whose stored length is more than
  `DURATION_TOLERANCE_MS` off gets the measured one;
- a current clip whose plan no longer covers the scene's current speech goes to draft
  (`audio_duration_changed`), as when new audio is approved;
- a lip-sync clip goes to draft too when an audio version it was made from changed by more
  than `LIP_SYNC_TOLERANCE_MS`: its driving audio was laid out with the wrong lengths. Less
  is the padding a headerless MP3 gains when decoded (about 60 ms), not speech; the clip
  keeps its approval rather than being paid for again;
- the current render goes to draft when any current speech changed (it cut the speech).
A completed project or episode is frozen: its fixes are reported, nothing is written. A
project whose render or a clip is generating is skipped (busy): run the repair again later.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.services.animation_service import ClipContext, clip_covers_audio, scene_audio_ms
from app.services.state_machine import (
    Invalidation,
    apply_audio_duration_change,
    apply_render_audio_duration_change,
    driving_audio_ids,
    is_audio_driven,
)

# A stored length this close to the measured one is left as it is.
DURATION_TOLERANCE_MS = 20
# A lip-sync clip is made again only for a larger change of its speech: a headerless MP3
# decodes about 60 ms longer than it was spoken (encoder delay and padding); 100 ms is
# 2.5 frames of a 25 fps talking head.
LIP_SYNC_TOLERANCE_MS = 100

_LIVE_STATUSES = (ContentStatus.approved, ContentStatus.pending_approval)


class SpeechKind(StrEnum):
    audio = "audio"
    line_audio = "line_audio"


class SkipReason(StrEnum):
    # A completed project or episode is frozen: reported only.
    completed = "completed"
    # Its render or a clip is generating: nothing changed, run the repair again later.
    busy = "busy"


@dataclass(frozen=True)
class SpeechMeasurement:
    """One stored speech file: its stored length and the length measured by decoding it."""

    kind: SpeechKind
    asset_id: uuid.UUID
    scene_id: uuid.UUID
    version: int
    stored_ms: int | None
    measured_ms: int


@dataclass(frozen=True)
class DurationFix:
    measurement: SpeechMeasurement
    is_current: bool

    @property
    def asset_id(self) -> uuid.UUID:
        return self.measurement.asset_id


@dataclass(frozen=True)
class ProjectRepairPlan:
    project_id: uuid.UUID
    fixes: tuple[DurationFix, ...]
    # Scenes whose current clip goes to draft.
    clip_scene_ids: frozenset[uuid.UUID]
    is_render_invalidated: bool
    skipped: SkipReason | None


def needs_fix(measurement: SpeechMeasurement) -> bool:
    stored = measurement.stored_ms
    return stored is None or abs(stored - measurement.measured_ms) > DURATION_TOLERANCE_MS


def _scene_speech_ids(project: Project, scene: Scene) -> set[uuid.UUID]:
    """The scene's current speech: its voiceover, or its lines' audio."""
    assets = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    return {asset.id for asset in assets if asset is not None}


def current_speech_ids(project: Project) -> set[uuid.UUID]:
    """The ids of every scene's current speech."""
    return {asset_id for scene in project.scenes for asset_id in _scene_speech_ids(project, scene)}


def _is_busy(project: Project) -> bool:
    render = project.current_render
    if render is not None and render.status is ContentStatus.generating:
        return True
    return any(
        scene.current_clip is not None and scene.current_clip.status is ContentStatus.generating
        for scene in project.scenes
    )


def _clip_goes_to_draft(
    project: Project,
    scene: Scene,
    fixed_ms: dict[uuid.UUID, int],
    current_fixed: set[uuid.UUID],
    lip_sync_moved: set[uuid.UUID],
    context: ClipContext,
) -> bool:
    clip = scene.current_clip
    if clip is None or clip.status not in _LIVE_STATUSES:
        return False
    if is_audio_driven(clip):
        # Its lips follow speech laid out with the old lengths.
        moved_ids = {str(asset_id) for asset_id in lip_sync_moved}
        return any(audio_id in moved_ids for audio_id in driving_audio_ids(clip))
    if not _scene_speech_ids(project, scene) & current_fixed:
        return False
    audio_ms = scene_audio_ms(project, scene, context.gaps, fixed_ms)
    return audio_ms is not None and not clip_covers_audio(clip, audio_ms, context)


def plan_project_repair(
    project: Project, measurements: list[SpeechMeasurement], context: ClipContext
) -> ProjectRepairPlan:
    """What the measured lengths change in `project` (its current assets loaded)."""
    current = current_speech_ids(project)
    fixes = tuple(
        DurationFix(measurement, is_current=measurement.asset_id in current)
        for measurement in measurements
        if needs_fix(measurement)
    )
    skipped: SkipReason | None = None
    if fixes and project.stage is ProjectStage.completed:
        skipped = SkipReason.completed
    elif fixes and _is_busy(project):
        skipped = SkipReason.busy
    if not fixes or skipped is not None:
        return ProjectRepairPlan(project.id, fixes, frozenset(), False, skipped)
    fixed_ms = {fix.asset_id: fix.measurement.measured_ms for fix in fixes}
    current_fixed = {fix.asset_id for fix in fixes if fix.is_current}
    lip_sync_moved = {
        fix.asset_id
        for fix in fixes
        if fix.measurement.stored_ms is None
        or abs(fix.measurement.measured_ms - fix.measurement.stored_ms) > LIP_SYNC_TOLERANCE_MS
    }
    clip_scene_ids = frozenset(
        scene.id
        for scene in project.scenes
        if _clip_goes_to_draft(project, scene, fixed_ms, current_fixed, lip_sync_moved, context)
    )
    render = project.current_render
    is_render_invalidated = (
        bool(current_fixed) and render is not None and render.status in _LIVE_STATUSES
    )
    return ProjectRepairPlan(project.id, fixes, clip_scene_ids, is_render_invalidated, None)


def apply_project_repair(
    project: Project,
    plan: ProjectRepairPlan,
    assets: dict[uuid.UUID, AudioAsset | LineAudioAsset],
) -> list[Invalidation]:
    """Store the measured lengths and send what they make stale to draft (the render first,
    so it keeps the reason `audio_duration_changed`). `assets` holds every fixed version."""
    if plan.skipped is not None:
        return []
    for fix in plan.fixes:
        assets[fix.asset_id].duration_ms = fix.measurement.measured_ms
    invalidations: list[Invalidation] = []
    if plan.is_render_invalidated:
        invalidations += apply_render_audio_duration_change(project)
    for scene in project.scenes:
        if scene.id in plan.clip_scene_ids:
            invalidations += apply_audio_duration_change(project, scene)
    return invalidations
