"""The Animation stage (CLAUDE.md §8 "Stage 4 — Animation"): clip plans and their cost,
queueing clips, approving and restoring them, and the video prompt.

Every scene becomes a clip made from its approved image by the server's AI clip engine
(M27: Wan 2.2 on RunPod, or the free placeholder), the lip-sync talking head, or a free
camera move (`VideoProviders`). The plan (segment lengths) comes from the scene's audio; the
cost from the plan and the GPU-time estimate. Paid work is queued only with the cost the
user saw (`expected_cost_usd`) and within the series' spending limit. The generation itself
runs in `workers/video_handler.py`.
"""

import asyncio
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    AmbientMode,
    ClipSource,
    ContentStatus,
    FeatureKey,
    JobType,
    MouthMotion,
    ProjectStage,
    VideoOperationStatus,
    VideoProviderName,
)
from app.db.models.asset import ImageAsset, VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.video_operation import VideoOperation
from app.errors import (
    CostChangedError,
    InvalidInputError,
    InvalidTransitionError,
    LipSyncNotPossibleError,
    NotFoundError,
)
from app.media.dialogue import dialogue_duration_ms, dialogue_segments
from app.media.ffmpeg import camera_motion_for
from app.providers.base import (
    AmbienceProvider,
    AspectRatio,
    CastMember,
    GeneratedMotionPrompt,
    MotionScene,
    TextProvider,
    VideoCapabilities,
    VideoProvider,
)
from app.services import storage_usage
from app.services.ambience_service import effective_ambient_mode
from app.services.asset_versions import list_versions, restore_version, start_new_version
from app.services.character_regions import (
    MAX_LIP_SYNC_CHARACTERS,
    missing_speaker_regions,
    needs_regions,
    scene_speakers,
    speaker_tracks,
)
from app.services.character_service import read_image
from app.services.clip_generation import nag_engines, new_generation
from app.services.clip_planning import (
    ClipPlan,
    exact_segment_ms,
    plan_clip,
    plan_exact_clip,
    scene_needed_ms,
)
from app.services.generation_access import check_feature, current_access
from app.services.job_service import create_job
from app.services.project_loading import get_project, get_scene
from app.services.project_settings import effective_settings
from app.services.regenerate_reasons import (
    CLIP_REASONS,
    RegenerateReason,
    check_reason,
    clip_correction,
    reason_payload,
    with_correction,
)
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator, check_budget, reserve
from app.services.state_machine import (
    DRIVING_AUDIO,
    END_FRAME,
    SPEAKER_REGIONS,
    Invalidation,
    apply_audio_duration_change,
    apply_driving_audio_change,
    apply_motion_prompt_edit,
    check_clip_not_generating,
    check_scenes_can_change,
    check_stage_reached,
    is_audio_driven,
    is_driven_by_current_speech,
    set_asset_status,
    uses_end_frame,
)
from app.services.video_providers import (
    VideoProviders,
    ambience_needs_prompt,
    is_platform_ambience,
    is_platform_provider,
    unavailable_reason,
)
from app.storage.local import LocalStorage, clip_segment_path, clip_upload_path

NEGATIVE_PROMPT = "text, captions, subtitles, speech bubbles, watermark, logo"
# M33: what Wan clips avoid (its own negative prompt input); the talking head ignores it.
# M35a: slow motion too. The Lightning workflow samples at cfg 1, where ComfyUI skips the
# negative pass: it takes effect only in the worker's `base_steps` pass (cfg 3.5).
WAN_NEGATIVE_PROMPT = (
    "deformed hands, extra fingers, extra limbs, face morphing, identity change, flicker, "
    f"jitter, slow motion, sluggish, frozen, {NEGATIVE_PROMPT}"
)
# Visible motion only: an AI clip is not lip-synced, so moving lips are described as motion
# and limited to the one speaker the motion prompt names (lip-sync clips follow the voice).
MOUTH_INSTRUCTIONS: dict[MouthMotion, str] = {
    MouthMotion.talking: (
        "Mouths: at any moment only the one character described as moving their lips does "
        "so, in the order described; every other mouth stays closed."
    ),
    MouthMotion.closed: "Mouths: every character keeps their mouth closed.",
}
# M36-0: "the rest moves naturally" invited gestures, and a hand entered from the bottom
# of the frame; the hands now stay where the image shows them.
LIP_SYNC_INSTRUCTION = (
    "The speaking character's lips follow the voice; their head and face move naturally. "
    "Hands and arms stay still where they are in the image; no new hands, arms, people, or "
    "objects enter the frame. The camera stays nearly still."
)
CONTINUATION_NOTE = (
    "This shot continues seamlessly from the given frame: same characters, same place, same "
    "lighting; keep the motion going."
)
# A cost the user saw and the cost now may differ by rounding in the UI only.
_COST_TOLERANCE = Decimal("0.005")

type EstimateScope = Literal["missing", "all"]


@dataclass(frozen=True)
class AnimationSettings:
    max_slowdown: float = 1.15
    max_segments: int = 3
    poll_interval_seconds: float = 10.0
    operation_timeout_seconds: float = 900.0
    concurrency: int = 5
    # M35a: operations at once per engine (a RunPod endpoint's Max workers); an engine
    # left out has only the overall `concurrency`.
    engine_concurrency: Mapping[VideoProviderName, int] = field(default_factory=dict)
    # M37: the engines whose clips use NAG (`clip_generation.nag_engines`).
    nag_engines: frozenset[VideoProviderName] = frozenset()
    # M38 (M23): one user's operations at once, unless an admin set theirs.
    user_concurrency: int = 2

    @classmethod
    def from_settings(cls, settings: Settings) -> "AnimationSettings":
        return cls(
            max_slowdown=settings.video_max_slowdown,
            max_segments=settings.video_max_segments_per_scene,
            poll_interval_seconds=settings.video_poll_interval_seconds,
            operation_timeout_seconds=settings.video_operation_timeout_seconds,
            concurrency=settings.video_concurrency,
            engine_concurrency={
                VideoProviderName.runpod_wan: settings.runpod_max_parallel_wan,
                VideoProviderName.runpod_talking_head: settings.runpod_max_parallel_talking_head,
            },
            nag_engines=nag_engines(settings),
            user_concurrency=settings.user_video_concurrency,
        )


@dataclass(frozen=True)
class ClipContext:
    """What planning and queueing clips need besides the project."""

    video_providers: VideoProviders
    estimator: CostEstimator
    animation: AnimationSettings
    gaps: DialogueGaps


# --- The video prompt --------------------------------------------------------------------


def build_video_prompt(
    *,
    motion_prompt: str,
    style_prompt: str,
    mouth_motion: MouthMotion,
    aspect_ratio: AspectRatio,
    is_audio_driven: bool = False,
) -> str:
    """Motion prompt + style + the mouth instruction of the setting + format rules. Wan
    makes no sound (M27): there is no sound line. A lip-sync clip (M25) moves the mouth with
    its driving audio instead of the mouth instruction."""
    orientation = "landscape" if aspect_ratio == "16:9" else "portrait"
    parts = [
        motion_prompt.strip(),
        f"Visual style: {style_prompt.strip()}" if style_prompt.strip() else "",
        LIP_SYNC_INSTRUCTION if is_audio_driven else MOUTH_INSTRUCTIONS[mouth_motion],
        f"{orientation} {aspect_ratio}. No text, no captions, no watermarks.",
    ]
    return "\n".join(part for part in parts if part)


def segment_prompt(prompt: str, segment_index: int) -> str:
    """The prompt of one segment: later segments continue from the previous last frame."""
    return prompt if segment_index == 0 else f"{CONTINUATION_NOTE}\n{prompt}"


# --- Plans and estimates -----------------------------------------------------------------


def scene_audio_ms(
    project: Project,
    scene: Scene,
    gaps: DialogueGaps,
    measured_ms: Mapping[uuid.UUID, int] | None = None,
) -> int | None:
    """The scene's current audio length: narration, or the assembled dialogue (lines and
    gaps). None while any of it has no measured duration. `measured_ms` replaces the stored
    length of the audio versions it names (a repair of stored lengths)."""
    lengths = measured_ms or {}
    if not project.is_cartoon:
        scene_audio = scene.current_audio
        if scene_audio is None:
            return None
        return lengths.get(scene_audio.id, scene_audio.duration_ms)
    durations: list[int] = []
    for line in scene.lines:
        line_audio = line.current_audio
        duration_ms = (
            lengths.get(line_audio.id, line_audio.duration_ms) if line_audio is not None else None
        )
        if duration_ms is None:
            return None
        durations.append(duration_ms)
    if not durations:
        return None
    segments = dialogue_segments(
        [line.character_id for line in scene.lines],
        durations,
        same_speaker_gap_ms=gaps.same_speaker_ms,
        speaker_change_gap_ms=gaps.speaker_change_ms,
    )
    return dialogue_duration_ms(segments)


@dataclass(frozen=True)
class SceneClipEstimate:
    scene_id: uuid.UUID
    needed_ms: int | None
    plan: ClipPlan | None
    cost_usd: Decimal
    # Why no plan: "no_audio" or "scene_too_long".
    problem: str | None = None
    # Who makes the scene's clip with its current source (None: no such engine here).
    provider: VideoProviderName | None = None
    # What every clip source would make of it (M25), for the clip card's switch.
    sources: tuple["ClipSourceOption", ...] = ()
    # M31: the sound generated after the clip by itself (None: none would follow).
    ambience_cost_usd: Decimal | None = None


@dataclass(frozen=True)
class ClipSourceOption:
    """One clip source of a scene: its provider, its cost (None: cannot be planned), and
    why it cannot be used (None: it can)."""

    source: ClipSource
    provider: VideoProviderName | None
    cost_usd: Decimal | None
    problem: str | None


# The model name a camera clip (budget mode) records.
CAMERA_MODEL = "camera-motion"


def camera_plan(needed_ms: int) -> ClipPlan:
    """A camera clip is drawn at any length: one segment of whole seconds covering the scene
    (the render trims the rest). It costs nothing."""
    return ClipPlan(segment_seconds=(max(1, math.ceil(needed_ms / 1000)),), needed_ms=needed_ms)


def is_camera(scene: Scene) -> bool:
    return scene.clip_source is ClipSource.camera


def is_lip_sync(scene: Scene) -> bool:
    return scene.clip_source is ClipSource.lip_sync


def scene_provider(project: Project, scene: Scene, context: ClipContext) -> VideoProvider:
    """Who makes the scene's clip (not a camera clip): the talking head for a lip-sync
    scene (M25), the server's AI clip engine otherwise."""
    if is_lip_sync(scene):
        return context.video_providers.talking_head()
    return context.video_providers.ai()


def plan_with(
    capabilities: VideoCapabilities, needed_ms: int, animation: AnimationSettings
) -> ClipPlan:
    """An exact-length clip (M25; an audio-driven clip is one segment, since its lips
    follow one audio), or fixed segment lengths (a provider without exact lengths)."""
    if capabilities.exact_length:
        return plan_exact_clip(
            needed_ms,
            max_seconds=capabilities.longest_seconds,
            fps=capabilities.fps,
            max_segments=1 if capabilities.supports_audio_driven else animation.max_segments,
        )
    return plan_clip(
        needed_ms,
        capabilities.segment_seconds,
        max_slowdown=animation.max_slowdown,
        max_segments=animation.max_segments,
    )


def plan_scene(project: Project, scene: Scene, context: ClipContext) -> tuple[str, ClipPlan]:
    """The model and plan for the scene's clip; 409 without audio or when too long (a
    camera clip is never too long)."""
    settings = effective_settings(project)
    audio_ms = scene_audio_ms(project, scene, context.gaps)
    if audio_ms is None:
        raise InvalidTransitionError(
            "The scene has no audio with a measured length yet.",
            details={"scene_id": str(scene.id), "reason": "no_audio"},
        )
    if is_camera(scene):
        return CAMERA_MODEL, camera_plan(scene_needed_ms(audio_ms))
    capabilities = scene_provider(project, scene, context).capabilities(settings.video_resolution)
    return capabilities.model, plan_with(capabilities, scene_needed_ms(audio_ms), context.animation)


def estimate_scene(project: Project, scene: Scene, context: ClipContext) -> SceneClipEstimate:
    sources = tuple(source_options(project, scene, context))
    provider = next(option.provider for option in sources if option.source is scene.clip_source)
    try:
        _, plan = plan_scene(project, scene, context)
    except InvalidTransitionError as error:
        audio_ms = scene_audio_ms(project, scene, context.gaps)
        return SceneClipEstimate(
            scene_id=scene.id,
            needed_ms=scene_needed_ms(audio_ms) if audio_ms is not None else None,
            plan=None,
            cost_usd=Decimal(0),
            problem=str(error.details.get("reason", "unplannable")),
            provider=provider,
            sources=sources,
        )
    cost = _clip_cost(scene, plan, context, project)
    sound = (
        automatic_sound(project, scene, provider, context.video_providers)
        if provider is not None
        else None
    )
    return SceneClipEstimate(
        scene_id=scene.id,
        needed_ms=plan.needed_ms,
        plan=plan,
        cost_usd=cost,
        provider=provider,
        sources=sources,
        ambience_cost_usd=(
            context.estimator.ambience(provider=sound.name, output_ms=plan.output_ms)
            if sound is not None
            else None
        ),
    )


def automatic_sound(
    project: Project,
    scene: Scene,
    clip_provider: VideoProviderName,
    video_providers: VideoProviders,
) -> AmbienceProvider | None:
    """M31: who makes the sound that follows a clip by itself, or None. Only a RunPod clip
    (Wan or lip-sync: they make no sound) of a scene that keeps its ambience gets one, when
    this server makes sounds and the user may use the engine (outside a request: the clip's
    job already passed the same role check); M31b ElevenLabs only with a sound description."""
    sound = video_providers.ambience()
    if sound is None or unavailable_reason(sound) is not None:
        return None
    if not is_platform_provider(clip_provider):
        return None
    if effective_ambient_mode(project, scene) is not AmbientMode.keep:
        return None
    if ambience_needs_prompt(sound.name) and not scene.ambience_prompt.strip():
        return None
    access = current_access()
    if (
        is_platform_ambience(sound.name)
        and access is not None
        and not access.may_use_platform_engines
    ):
        return None
    return sound


def source_options(project: Project, scene: Scene, context: ClipContext) -> list[ClipSourceOption]:
    """AI, lip-sync, and camera for one scene (M25): the provider, the cost, and why a
    source cannot be used: `engine_not_allowed` (the user's role), `engine_not_configured`
    (this server), a `lip_sync_not_possible` reason, `no_audio`, or `scene_too_long`."""
    settings = effective_settings(project)
    audio_ms = scene_audio_ms(project, scene, context.gaps)
    access = current_access()
    may_use_platform = access is None or access.may_use_platform_engines
    options: list[ClipSourceOption] = []
    for source in ClipSource:
        if source is ClipSource.camera:
            options.append(
                ClipSourceOption(
                    source=source,
                    provider=VideoProviderName.camera,
                    cost_usd=Decimal(0) if audio_ms is not None else None,
                    problem=None if audio_ms is not None else "no_audio",
                )
            )
            continue
        try:
            provider = (
                context.video_providers.talking_head()
                if source is ClipSource.lip_sync
                else context.video_providers.ai()
            )
        except InvalidTransitionError:
            options.append(ClipSourceOption(source, None, None, "engine_not_configured"))
            continue
        problems: list[str | None] = []
        if is_platform_provider(provider.name):
            problems.append(None if may_use_platform else "engine_not_allowed")
            problems.append("engine_not_configured" if unavailable_reason(provider) else None)
        if source is ClipSource.lip_sync:
            problems.append(lip_sync_problem(project, scene))
        elif uses_end_frame(scene) and approved_end_frame(scene) is None:
            problems.append("end_frame_missing")
        cost: Decimal | None = None
        if audio_ms is None:
            problems.append("no_audio")
        else:
            capabilities = provider.capabilities(settings.video_resolution)
            try:
                plan = plan_with(capabilities, scene_needed_ms(audio_ms), context.animation)
            except InvalidTransitionError as error:
                problems.append(str(error.details.get("reason", "unplannable")))
            else:
                cost = context.estimator.video(
                    provider=provider.name,
                    output_ms=plan.output_ms,
                    segments=len(plan.segment_seconds),
                )
        problem = next((item for item in problems if item is not None), None)
        options.append(ClipSourceOption(source, provider.name, cost, problem))
    return options


def _clip_cost(scene: Scene, plan: ClipPlan, context: ClipContext, project: Project) -> Decimal:
    """What the clip costs: nothing for a camera clip, its provider's price otherwise."""
    if is_camera(scene):
        return Decimal(0)
    return context.estimator.video(
        provider=scene_provider(project, scene, context).name,
        output_ms=plan.output_ms,
        segments=len(plan.segment_seconds),
    )


def segment_output_ms(clip: VideoClipAsset, provider: VideoProvider) -> list[int]:
    """The length each segment of a clip version is generated with: its exact share of the
    scene in whole frames (M25), or whole seconds (a provider without exact lengths)."""
    capabilities = provider.capabilities(clip.resolution)
    count = len(clip.segment_seconds)
    if capabilities.exact_length and clip.target_duration_ms:
        return [exact_segment_ms(clip.target_duration_ms, count, capabilities.fps)] * count
    return [seconds * 1000 for seconds in clip.segment_seconds]


LIP_SYNC_PROBLEMS: dict[str, str] = {
    "no_character_shown": "The scene's image shows no character, so no lips can follow the voice.",
    "too_many_characters": f"Lip-sync follows at most {MAX_LIP_SYNC_CHARACTERS} characters in "
    "the picture; show fewer or use an AI clip.",
    "no_speaker_shown": "No character shown in the scene speaks.",
    "regions_missing": "Mark where each speaking character is in the image first (Detect).",
    "audio_not_approved": "Approve the scene's audio first: the lips follow it.",
}


def lip_sync_speaker(project: Project, scene: Scene) -> uuid.UUID | None:
    """The one character shown in an episode scene who speaks (None: none or several)."""
    speakers = scene_speakers(scene)
    return next(iter(speakers)) if len(speakers) == 1 else None


def lip_sync_tracks(project: Project, scene: Scene) -> list[dict[str, Any]]:
    """The voices of a lip-sync clip with several characters in the picture, each routed to
    its character's box (M26, `[{"character_id", "box"}]`); empty when one voice drives the
    whole frame: a narration scene, one character shown, or only one of them visible."""
    if not needs_regions(project, scene):
        return []
    tracks = speaker_tracks(scene)
    return tracks if len(tracks) > 1 else []


def lip_sync_problem(project: Project, scene: Scene, *, check_regions: bool = True) -> str | None:
    """Why the scene's clip cannot be lip-synced, or None. A narration scene follows its
    voiceover (the UI warns that it suits an image with one speaking face). An episode
    scene shows 1 to 4 characters, at least one of whom speaks; with several, every
    speaking one needs its box on the image (M26; `check_regions=False` when the scene only
    switches to lip-sync: detection starts then)."""
    if project.is_cartoon:
        shown = scene.character_ids
        if not shown:
            return "no_character_shown"
        if len(shown) > MAX_LIP_SYNC_CHARACTERS:
            return "too_many_characters"
        if not scene_speakers(scene):
            return "no_speaker_shown"
        if check_regions and needs_regions(project, scene) and missing_speaker_regions(scene):
            return "regions_missing"
    speech = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    if not speech or any(
        audio is None or audio.status is not ContentStatus.approved for audio in speech
    ):
        return "audio_not_approved"
    return None


def check_lip_sync_possible(project: Project, scene: Scene, *, check_regions: bool = True) -> None:
    """409 `lip_sync_not_possible` with the reason."""
    problem = lip_sync_problem(project, scene, check_regions=check_regions)
    if problem is not None:
        raise LipSyncNotPossibleError(
            LIP_SYNC_PROBLEMS[problem], details={"scene_id": str(scene.id), "reason": problem}
        )


def driving_audio_snapshot(project: Project, scene: Scene) -> list[dict[str, Any]]:
    """What a lip-sync clip is made from, in order (`reference_snapshot` entries): the
    voiceover, or every line's audio with its speaker and whether some lips follow it (the
    other lines keep their place on the timeline as silence). With several characters in
    the picture (M26), a last `speaker_regions` entry: the image and each voice's character
    and box, in order; a line `speaks` when its speaker has a voice."""
    if not project.is_cartoon:
        audio = scene.current_audio
        if audio is None:
            raise ValueError(f"Scene {scene.id} has no audio.")
        return [{"type": DRIVING_AUDIO, "id": str(audio.id), "speaks": True}]
    tracks = lip_sync_tracks(project, scene)
    voiced = (
        {track["character_id"] for track in tracks}
        if tracks
        else {str(speaker)}
        if (speaker := lip_sync_speaker(project, scene)) is not None
        else set()
    )
    entries: list[dict[str, Any]] = []
    for line in scene.lines:
        if line.current_audio is None:
            raise ValueError(f"Line {line.id} has no audio.")
        speaker_id = str(line.character_id) if line.character_id else None
        entries.append(
            {
                "type": DRIVING_AUDIO,
                "id": str(line.current_audio.id),
                "speaker_id": speaker_id,
                "speaks": speaker_id is not None and speaker_id in voiced,
            }
        )
    if tracks:
        image = scene.current_image
        if image is None:
            raise ValueError(f"Scene {scene.id} has no image.")
        entries.append({"type": SPEAKER_REGIONS, "image_id": str(image.id), "speakers": tracks})
    return entries


def check_platform_provider_available(provider: VideoProvider) -> None:
    """409 `engine_not_configured` for a platform engine this server cannot call (M25)."""
    if not is_platform_provider(provider.name):
        return
    reason = unavailable_reason(provider)
    if reason is not None:
        raise InvalidTransitionError(
            f"The {provider.name.value} video engine is not available on this server: {reason}",
            details={"provider": provider.name.value, "reason": "engine_not_configured"},
        )


def needs_clip(scene: Scene) -> bool:
    clip = scene.current_clip
    return clip is None or clip.status in (ContentStatus.draft, ContentStatus.failed)


def estimate_project(
    project: Project, context: ClipContext, *, scope: EstimateScope
) -> list[SceneClipEstimate]:
    """Per scene (every scene, or those lacking a clip), in scene order."""
    scenes = project.scenes if scope == "all" else [s for s in project.scenes if needs_clip(s)]
    return [estimate_scene(project, scene, context) for scene in scenes]


def check_expected_cost(expected_usd: Decimal, actual_usd: Decimal) -> None:
    if abs(expected_usd - actual_usd) > _COST_TOLERANCE:
        raise CostChangedError(
            f"The clips now cost about ${actual_usd:.2f}, not ${expected_usd:.2f}; check the "
            "new estimate and try again.",
            details={"estimate_usd": float(actual_usd), "expected_usd": float(expected_usd)},
        )


# --- Queueing ------------------------------------------------------------------------------


def _check_can_animate(scene: Scene) -> ImageAsset:
    """The approved image the clip starts from; 409 unless the scene can be animated."""
    image = scene.current_image
    if image is None or image.status is not ContentStatus.approved or image.file_path is None:
        raise InvalidTransitionError(
            "Approve the scene's image before animating it.",
            details={"scene_id": str(scene.id), "reason": "image_not_approved"},
        )
    if not is_camera(scene) and not scene.motion_prompt.strip():
        raise InvalidTransitionError(
            "Write the scene's motion prompt before animating it.",
            details={"scene_id": str(scene.id), "reason": "motion_prompt_missing"},
        )
    check_clip_not_generating(scene)
    return image


def approved_end_frame(scene: Scene) -> ImageAsset | None:
    """M33 Q6: the scene's approved end frame with its file (None: none)."""
    end_frame = scene.current_end_frame
    if end_frame is None or end_frame.status is not ContentStatus.approved:
        return None
    return end_frame if end_frame.file_path is not None else None


def _end_frame_of(scene: Scene) -> ImageAsset | None:
    """The end frame an AI clip ends on (M33 Q6; None for the end frame off, camera moves,
    and lip-sync); 409 `end_frame_missing` while it is on and not approved."""
    if is_camera(scene) or is_lip_sync(scene) or not uses_end_frame(scene):
        return None
    end_frame = approved_end_frame(scene)
    if end_frame is None:
        raise InvalidTransitionError(
            "Approve the scene's end frame before animating it (or switch the end frame off).",
            details={"scene_id": str(scene.id), "reason": "end_frame_missing"},
        )
    return end_frame


def _check_audio_approved(project: Project, scene: Scene) -> None:
    speech = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    if not speech or any(
        audio is None or audio.status is not ContentStatus.approved for audio in speech
    ):
        raise InvalidTransitionError(
            "Approve the scene's audio before animating it: the clip length comes from it.",
            details={"scene_id": str(scene.id), "reason": "audio_not_approved"},
        )


async def _start_clip_versions(
    session: AsyncSession,
    project: Project,
    scenes: Sequence[Scene],
    context: ClipContext,
    *,
    reason: RegenerateReason | None = None,
) -> list[tuple[VideoClipAsset, Decimal]]:
    settings = effective_settings(project)
    planned: list[tuple[Scene, ImageAsset, str, ClipPlan, Decimal]] = []
    for scene in scenes:
        image = _check_can_animate(scene)
        _end_frame_of(scene)
        _check_audio_approved(project, scene)
        if is_lip_sync(scene):
            check_lip_sync_possible(project, scene)
        if not is_camera(scene):
            check_platform_provider_available(scene_provider(project, scene, context))
        model, plan = plan_scene(project, scene, context)
        planned.append((scene, image, model, plan, _clip_cost(scene, plan, context, project)))
    started: list[tuple[VideoClipAsset, Decimal]] = []
    for scene, image, model, plan, cost in planned:
        provider = (
            VideoProviderName.camera
            if is_camera(scene)
            else scene_provider(project, scene, context).name
        )
        clip = VideoClipAsset(
            prompt_snapshot=(
                f"Camera motion: {camera_motion_for(scene.position)}"
                if is_camera(scene)
                else with_correction(
                    build_video_prompt(
                        motion_prompt=scene.motion_prompt,
                        style_prompt=settings.style_prompt,
                        mouth_motion=settings.mouth_motion,
                        aspect_ratio=settings.aspect_ratio,
                        is_audio_driven=is_lip_sync(scene),
                    ),
                    clip_correction(reason),
                )
            ),
            reference_snapshot=[
                {"type": "scene_image", "id": str(image.id)},
                *(driving_audio_snapshot(project, scene) if is_lip_sync(scene) else []),
                *_end_frame_snapshot(scene),
            ],
            provider=provider,
            model=model,
            resolution=settings.video_resolution,
            segment_seconds=list(plan.segment_seconds),
            target_duration_ms=plan.needed_ms,
            estimated_cost_usd=cost,
            # M37: a new seed for every new version, and NAG where the engine uses it.
            generation=new_generation(provider, context.animation.nag_engines),
        )
        started.append((await start_new_version(session, project, scene, clip), cost))
    return started


def _end_frame_snapshot(scene: Scene) -> list[dict[str, Any]]:
    end_frame = _end_frame_of(scene)
    return [{"type": END_FRAME, "id": str(end_frame.id)}] if end_frame is not None else []


def _clip_job(session: AsyncSession, project: Project, clip: VideoClipAsset, cost: Decimal) -> Job:
    """A paid `generate_clip` job, or a free `make_camera_clip` job for a camera clip."""
    if clip.provider is VideoProviderName.camera:
        return create_job(
            session,
            project,
            JobType.make_camera_clip,
            target_id=clip.id,
            payload={"scene_id": str(clip.scene_id), "version": clip.version},
        )
    if clip.provider is VideoProviderName.runpod_talking_head:
        check_feature(FeatureKey.lip_sync)
    job = create_job(
        session,
        project,
        JobType.generate_clip,
        target_id=clip.id,
        payload={"scene_id": str(clip.scene_id), "version": clip.version},
        platform_engine=is_platform_provider(clip.provider),
    )
    job.estimated_cost_usd = cost
    return job


async def queue_clips(
    session: AsyncSession,
    project: Project,
    context: ClipContext,
    *,
    include_existing: bool,
    expected_cost_usd: Decimal,
) -> list[Job]:
    """ "Generate all clips": a clip version per scene lacking one (every scene with
    `include_existing`); commits. 409 before the Animation stage, while the render is
    generating, for a scene without an approved image / audio or a motion prompt, a scene
    too long for the segment limit, when `expected_cost_usd` is not the cost now
    (`cost_changed`), and past the series' spending limit (`budget_exceeded`). `project`
    must be locked."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    scenes = project.scenes if include_existing else [s for s in project.scenes if needs_clip(s)]
    if not scenes:
        raise InvalidTransitionError("Every scene already has a clip.")
    return await _queue(session, project, scenes, context, expected_cost_usd)


async def queue_clip_regeneration(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    context: ClipContext,
    *,
    expected_cost_usd: Decimal,
    reason: RegenerateReason | None = None,
) -> Job:
    """A new clip version for one scene (the full price again); commits. M33: a `reason`
    is kept on the job and adds a correction line to the prompt."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    check_reason(reason, CLIP_REASONS, "a clip")
    (job,) = await _queue(session, project, [scene], context, expected_cost_usd, reason=reason)
    return job


async def _queue(
    session: AsyncSession,
    project: Project,
    scenes: Sequence[Scene],
    context: ClipContext,
    expected_cost_usd: Decimal,
    *,
    reason: RegenerateReason | None = None,
) -> list[Job]:
    started = await _start_clip_versions(session, project, scenes, context, reason=reason)
    total = sum((cost for _, cost in started), Decimal(0))
    check_expected_cost(expected_cost_usd, total)
    await check_budget(session, project.series, total, owner_id=project.owner_id)
    jobs = [_clip_job(session, project, clip, cost) for clip, cost in started]
    # M36: jobs of one request share `created_at`; a millisecond per scene, counted back
    # from the transaction's `now()` (so every job is ready at once), makes the runner
    # (ordered by `created_at, run_after`) send them in scene order.
    now = await session.scalar(select(func.now()))
    for index, job in enumerate(jobs):
        job.payload = {**job.payload, **reason_payload(reason)}
        if now is not None:
            job.run_after = now - timedelta(milliseconds=len(jobs) - index)
    await session.commit()
    return jobs


# --- Continue a failed clip: keep the paid segments, make only the rest ----------------------

type ContinuationProblem = Literal[
    "not_failed", "nothing_finished", "image_changed", "provider_changed"
]


@dataclass(frozen=True)
class ClipContinuation:
    """What "Continue" would do for a failed clip: keep its finished segments (already
    paid) and generate only the rest, for `cost_usd`; `problem` says why it cannot."""

    finished: list[VideoOperation]
    total_segments: int
    remaining_seconds: int
    cost_usd: Decimal
    problem: ContinuationProblem | None


async def clip_continuation(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    context: ClipContext,
) -> ClipContinuation:
    """Segments run in order, so the finished ones are the first few; the rest is priced
    with the clip's own provider."""
    finished = list(
        await session.scalars(
            select(VideoOperation)
            .where(
                VideoOperation.clip_asset_id == clip.id,
                VideoOperation.status == VideoOperationStatus.succeeded,
                VideoOperation.file_path.is_not(None),
            )
            .order_by(VideoOperation.segment_index)
        )
    )
    finished = [op for index, op in enumerate(finished) if op.segment_index == index]
    remaining = sum(clip.segment_seconds[len(finished) :])
    image = scene.current_image
    provider = context.video_providers.by_name(clip.provider)
    remaining_ms = (
        sum(segment_output_ms(clip, provider)[len(finished) :])
        if provider is not None
        else remaining * 1000
    )
    problem: ContinuationProblem | None = None
    if clip.status is not ContentStatus.failed or not clip.is_current:
        problem = "not_failed"
    elif provider is None:
        problem = "provider_changed"
    elif not finished:
        problem = "nothing_finished"
    elif (
        image is None
        or image.status is not ContentStatus.approved
        or {"type": "scene_image", "id": str(image.id)} not in clip.reference_snapshot
    ):
        problem = "image_changed"
    return ClipContinuation(
        finished=finished,
        total_segments=len(clip.segment_seconds),
        remaining_seconds=remaining,
        cost_usd=context.estimator.video(
            provider=clip.provider,
            output_ms=remaining_ms,
            segments=len(clip.segment_seconds) - len(finished),
        ),
        problem=problem,
    )


async def scene_clip(
    session: AsyncSession, scene_id: uuid.UUID, clip_id: uuid.UUID
) -> VideoClipAsset:
    """One clip version of the scene; 404 for another scene's (or user's) clip."""
    _, scene = await get_scene(session, scene_id)
    clip = await session.get(VideoClipAsset, clip_id)
    if clip is None or clip.scene_id != scene.id:
        raise NotFoundError("Clip not found.", {"clip_id": str(clip_id)})
    return clip


async def queue_clip_continuation(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    clip: VideoClipAsset,
    context: ClipContext,
    *,
    expected_cost_usd: Decimal,
    storage: LocalStorage,
) -> Job:
    """A new clip version that reuses the failed version's finished segments (their files
    are shared, their cost is already recorded) and generates only the rest, with the same
    prompt, plan, model, and resolution; commits. 409 like a regeneration, and when the
    clip is not the scene's failed current clip, has no finished segment, the scene's image
    changed, or another video provider is configured; `cost_changed` and
    `budget_exceeded` as for any paid clip. `project` must be locked."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    check_clip_not_generating(scene)
    continuation = await clip_continuation(session, project, scene, clip, context)
    if continuation.problem is not None:
        raise InvalidTransitionError(
            "This clip cannot be continued; generate a new clip instead.",
            details={"scene_id": str(scene.id), "reason": continuation.problem},
        )
    check_expected_cost(expected_cost_usd, continuation.cost_usd)
    await check_budget(session, project.series, continuation.cost_usd, owner_id=project.owner_id)
    new_clip = await start_new_version(
        session,
        project,
        scene,
        VideoClipAsset(
            prompt_snapshot=clip.prompt_snapshot,
            reference_snapshot=list(clip.reference_snapshot),
            provider=clip.provider,
            model=clip.model,
            resolution=clip.resolution,
            segment_seconds=list(clip.segment_seconds),
            target_duration_ms=clip.target_duration_ms,
            estimated_cost_usd=continuation.cost_usd,
            # M37: the rest of the same clip, sampled like its first segments.
            generation=clip.generation,
        ),
    )
    job = _clip_job(session, project, new_clip, continuation.cost_usd)
    await session.flush()
    for operation in continuation.finished:
        if operation.file_path is None:
            continue
        segment_path = clip_segment_path(
            project.id, scene.id, new_clip.version, operation.segment_index
        )
        await storage.remove_orphan_file(segment_path)
        await storage.share_file(operation.file_path, segment_path)
        # Already generated and paid: the job sees it finished and starts the next one.
        session.add(
            VideoOperation(
                clip_asset_id=new_clip.id,
                segment_index=operation.segment_index,
                job_id=job.id,
                api_key_id=operation.api_key_id,
                status=VideoOperationStatus.succeeded,
                duration_seconds=operation.duration_seconds,
                file_path=segment_path,
                started_at=operation.started_at,
                finished_at=operation.finished_at,
            )
        )
    await session.commit()
    return job


# --- Own media: an uploaded video as the clip --------------------------------------------------

# The prompt snapshot of a clip the user uploaded.
UPLOADED_CLIP_SNAPSHOT = "Uploaded by the user."
UPLOAD_MODEL = "upload"


async def queue_uploaded_clip(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    context: ClipContext,
    *,
    incoming: Path,
    storage: LocalStorage,
) -> Job:
    """The user's own video as the scene's new clip version: the received file
    (`incoming`, in the request's upload work dir) is kept as the version's upload and a
    free `import_clip` job checks and converts it; commits. 409 like a clip generation:
    before the Animation stage, while the render is generating, without an approved image
    and audio, or while a clip of the scene is generating. `project` must be locked."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    image = scene.current_image
    if image is None or image.status is not ContentStatus.approved:
        raise InvalidTransitionError(
            "Approve the scene's image before adding its clip.",
            details={"scene_id": str(scene.id), "reason": "image_not_approved"},
        )
    check_clip_not_generating(scene)
    _check_audio_approved(project, scene)
    audio_ms = scene_audio_ms(project, scene, context.gaps)
    if audio_ms is None:
        raise InvalidTransitionError(
            "The scene has no audio with a measured length yet.",
            details={"scene_id": str(scene.id), "reason": "no_audio"},
        )
    settings = effective_settings(project)
    clip = await start_new_version(
        session,
        project,
        scene,
        VideoClipAsset(
            prompt_snapshot=UPLOADED_CLIP_SNAPSHOT,
            reference_snapshot=[{"type": "scene_image", "id": str(image.id)}],
            provider=VideoProviderName.upload,
            model=UPLOAD_MODEL,
            resolution=settings.video_resolution,
            segment_seconds=[],
            target_duration_ms=scene_needed_ms(audio_ms),
            estimated_cost_usd=Decimal(0),
        ),
    )
    upload_path = clip_upload_path(project.id, scene.id, clip.version)
    size = (await asyncio.to_thread(incoming.stat)).st_size
    await storage_usage.reserve_upload(session, storage, project.owner_id, size)
    await storage.remove_orphan_file(upload_path)
    await storage.move_into_place(incoming, upload_path)
    job = create_job(
        session,
        project,
        JobType.import_clip,
        target_id=clip.id,
        payload={"scene_id": str(scene.id), "version": clip.version},
    )
    await session.commit()
    return job


# --- Review ---------------------------------------------------------------------------------


def approve_clip(project: Project, scene: Scene) -> list[Invalidation]:
    clip = scene.current_clip
    if clip is None:
        raise NotFoundError("The scene has no clip.", {"scene_id": str(scene.id)})
    return set_asset_status(project, clip, ContentStatus.approved)


async def approve_scene_clip(session: AsyncSession, scene_id: uuid.UUID) -> tuple[Project, Scene]:
    project, scene = await get_scene(session, scene_id, for_update=True)
    approve_clip(project, scene)
    await session.commit()
    return project, scene


async def approve_pending_clips(session: AsyncSession, project_id: uuid.UUID) -> Project:
    """Approve every scene's current clip that waits for review; 409 if none does."""
    project = await get_project(session, project_id, for_update=True)
    pending = [
        scene
        for scene in project.scenes
        if scene.current_clip is not None
        and scene.current_clip.status is ContentStatus.pending_approval
    ]
    if not pending:
        raise InvalidTransitionError(
            "No scene clip waits for approval.", {"project_id": str(project.id)}
        )
    for scene in pending:
        approve_clip(project, scene)
    await session.commit()
    return project


async def list_scene_clips(session: AsyncSession, scene_id: uuid.UUID) -> list[VideoClipAsset]:
    _, scene = await get_scene(session, scene_id)
    return await list_versions(session, VideoClipAsset, scene.id)


async def restore_scene_clip(
    session: AsyncSession, scene_id: uuid.UUID, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older clip version current again, back in review; commits. 409 before the
    Animation stage or while the video renders; 404 for another scene's version."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    clip = await session.get(VideoClipAsset, asset_id, populate_existing=True)
    if clip is None or clip.scene_id != scene.id:
        raise NotFoundError(
            "Clip version not found for this scene.",
            {"scene_id": str(scene.id), "asset_id": str(asset_id)},
        )
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    invalidations = await restore_version(session, project, scene, clip)
    await session.commit()
    return invalidations


def fit_clip_to_audio(project: Project, scene: Scene, context: ClipContext) -> list[Invalidation]:
    """After the scene's audio is approved: a clip whose plan no longer covers the new
    length goes to draft (`audio_duration_changed`); one that still fits is kept."""
    clip = scene.current_clip
    audio_ms = scene_audio_ms(project, scene, context.gaps)
    if clip is None or audio_ms is None:
        return []
    if is_audio_driven(clip):
        # A lip-sync clip (M25) fits only the speech it was made from.
        if is_driven_by_current_speech(project, scene, clip):
            return []
        return apply_driving_audio_change(project, scene)
    if clip_covers_audio(clip, audio_ms, context):
        return []
    return apply_audio_duration_change(project, scene)


def clip_covers_audio(clip: VideoClipAsset, audio_ms: int, context: ClipContext) -> bool:
    """Whether the clip's plan covers a scene of `audio_ms` speech (slowed down within
    VIDEO_MAX_SLOWDOWN at most)."""
    provider = context.video_providers.by_name(clip.provider)
    planned_ms = (
        sum(segment_output_ms(clip, provider))
        if provider is not None
        else sum(clip.segment_seconds) * 1000
    )
    return scene_needed_ms(audio_ms) <= planned_ms * context.animation.max_slowdown


# --- Motion prompts --------------------------------------------------------------------------


@dataclass(frozen=True)
class SpokenLine:
    """One line as the motion prompt writer sees it."""

    speaker: str | None  # None: the narrator
    is_in_picture: bool
    text: str
    start_ms: int | None = None
    end_ms: int | None = None


def describe_speech(lines: Sequence[SpokenLine]) -> str:
    """Who speaks when, so only the speaker in the picture moves their lips, in order.
    Times are seconds in the scene, when every line's audio is measured."""
    rows = []
    for line in lines:
        if line.speaker is None:
            who = "Narrator (off screen)"
        elif line.is_in_picture:
            who = f"{line.speaker} (in the picture)"
        else:
            who = f"{line.speaker} (off screen)"
        when = (
            f"{line.start_ms / 1000:.1f}-{line.end_ms / 1000:.1f} s, "
            if line.start_ms is not None and line.end_ms is not None
            else ""
        )
        rows.append(f"- {when}{who}: {line.text.strip()}")
    return "\n".join(rows)


def scene_speech(project: Project, scene: Scene, gaps: DialogueGaps) -> str:
    if not project.is_cartoon:
        return describe_speech([SpokenLine(None, False, scene.narration)])
    names = {character.id: character.name for character in project.cast}
    shown = set(scene.character_ids)
    durations = [
        line.current_audio.duration_ms if line.current_audio is not None else None
        for line in scene.lines
    ]
    timings: list[tuple[int | None, int | None]] = [(None, None)] * len(scene.lines)
    measured = [duration for duration in durations if duration is not None]
    if scene.lines and len(measured) == len(durations):
        segments = dialogue_segments(
            [line.character_id for line in scene.lines],
            measured,
            same_speaker_gap_ms=gaps.same_speaker_ms,
            speaker_change_gap_ms=gaps.speaker_change_ms,
        )
        timings = [(s.offset_ms, s.offset_ms + s.duration_ms) for s in segments]
    return describe_speech(
        [
            SpokenLine(
                speaker=names.get(line.character_id, "Narrator") if line.character_id else None,
                is_in_picture=line.character_id in shown,
                text=line.text,
                start_ms=start_ms,
                end_ms=end_ms,
            )
            for line, (start_ms, end_ms) in zip(scene.lines, timings, strict=True)
        ]
    )


def clip_issue_problems(clip: VideoClipAsset | None) -> list[str]:
    """M33: what the check of a clip found, major first, as problems for the motion
    prompt writer."""
    issues = (clip.review or {}).get("issues", []) if clip is not None else []
    return [str(issue["detail"]) for issue in issues if str(issue.get("detail", "")).strip()]


def characters_shown(project: Project, scene: Scene) -> list[CastMember]:
    """The characters a scene's image shows (an episode's cast, or M34 a narration
    project's library characters), for the motion prompt and the clip check."""
    by_id = {character.id: character for character in project.scene_cast}
    return [
        CastMember(
            name=by_id[character_id].name,
            personality=by_id[character_id].personality,
            visual_description=by_id[character_id].visual_description,
        )
        for character_id in scene.character_ids
        if character_id in by_id
    ]


def _clip_seconds(project: Project, scene: Scene, context: ClipContext) -> int:
    """The planned clip length, or the longest segment when it cannot be planned yet."""
    try:
        _, plan = plan_scene(project, scene, context)
    except InvalidTransitionError:
        settings = effective_settings(project)
        capabilities = scene_provider(project, scene, context).capabilities(
            settings.video_resolution
        )
        return capabilities.longest_seconds
    return math.ceil(plan.output_ms / 1000)


async def queue_motion_prompts(
    session: AsyncSession,
    project: Project,
    *,
    include_existing: bool,
    estimator: CostEstimator,
    scene_ids: Sequence[uuid.UUID] | None = None,
    fix_issues: bool = False,
) -> Job:
    """Queue motion prompts for the scenes with an approved image and an empty prompt
    (every such scene with `include_existing`; with `scene_ids`, only those scenes, their
    prompts rewritten); commits. 422 for a scene of another project; 409 before the
    Animation stage, while the render is generating, when there is nothing to write, or past
    the spending limit. The prompts each scene had are kept in the payload: a scene edited
    meanwhile is left alone."""
    check_stage_reached(project, ProjectStage.animation)
    check_scenes_can_change(project)
    wanted = set(scene_ids) if scene_ids is not None else None
    if wanted is not None and not wanted <= {scene.id for scene in project.scenes}:
        raise InvalidInputError("Every scene must belong to this project.")
    scenes = [
        scene
        for scene in project.scenes
        if scene.current_image is not None
        and scene.current_image.status is ContentStatus.approved
        and (
            scene.id in wanted
            if wanted is not None
            else include_existing or not scene.motion_prompt.strip()
        )
    ]
    if not scenes:
        raise InvalidTransitionError(
            "No scene with an approved image needs a motion prompt.",
            details={"project_id": str(project.id)},
        )
    # M33 "Fix the motion prompt": what each scene's clip check found, read now.
    problems: dict[str, list[str]] = {}
    if fix_issues:
        if wanted is None:
            raise InvalidInputError("Fixing issues needs the scenes (`scene_ids`).")
        problems = {
            str(scene.id): found
            for scene in scenes
            if (found := clip_issue_problems(scene.current_clip))
        }
        if not problems:
            raise InvalidTransitionError(
                "The check found nothing to fix in these scenes' clips.",
                details={"project_id": str(project.id)},
            )
    job = create_job(
        session,
        project,
        JobType.generate_motion_prompts,
        payload={
            "scene_ids": [str(scene.id) for scene in scenes],
            "previous": {str(scene.id): scene.motion_prompt for scene in scenes},
            **({"problems": problems} if problems else {}),
        },
    )
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


# Motion prompt calls one job makes at once.
MOTION_PROMPT_CONCURRENCY = 3


async def write_motion_prompts(
    session: AsyncSession,
    job: Job,
    *,
    text_provider: TextProvider,
    storage: LocalStorage,
    context: ClipContext,
) -> None:
    """The `generate_motion_prompts` job: one multimodal text call per scene (read first,
    no lock held), then save each prompt unless the scene was edited meanwhile or its clip is
    generating. A new prompt on a scene with a clip makes the clip draft (§5)."""
    if job.project_id is None:
        raise ValueError(f"Job {job.id} has no project.")
    project = await get_project(session, job.project_id)
    settings = effective_settings(project)
    wanted = {uuid.UUID(value) for value in job.payload.get("scene_ids", [])}
    requests: list[tuple[uuid.UUID, MotionScene]] = []
    for scene in project.scenes:
        image = scene.current_image
        if scene.id not in wanted or image is None or image.file_path is None:
            continue
        requests.append(
            (
                scene.id,
                MotionScene(
                    scene_number=scene.position + 1,
                    image=await read_image(storage, image.file_path),
                    image_prompt=scene.image_prompt,
                    speech=scene_speech(project, scene, context.gaps),
                    characters=characters_shown(project, scene),
                    clip_seconds=_clip_seconds(project, scene, context),
                    # A lip-sync clip's lips follow the voice, whatever the setting.
                    mouth_motion=(
                        "lip_sync" if is_lip_sync(scene) else settings.mouth_motion.value
                    ),
                    tone=project.series.tone if project.series is not None else "",
                    problems=tuple(job.payload.get("problems", {}).get(str(scene.id), [])),
                    wants_end_state=uses_end_frame(scene),
                ),
            )
        )
    await session.commit()

    # Release 1.9: the calls are independent; a few at once (9 scenes took ~100 s one by one).
    limit = asyncio.Semaphore(MOTION_PROMPT_CONCURRENCY)

    async def write(request: MotionScene) -> GeneratedMotionPrompt:
        async with limit:
            return await text_provider.write_motion_prompt(scene=request)

    answers = await asyncio.gather(*(write(request) for _, request in requests))
    written = {scene_id: answer for (scene_id, _), answer in zip(requests, answers, strict=True)}

    project = await get_project(session, job.project_id, for_update=True)
    previous = job.payload.get("previous", {})
    for scene in project.scenes:
        answer = written.get(scene.id)
        if answer is None or scene.motion_prompt != previous.get(str(scene.id), ""):
            continue
        clip = scene.current_clip
        if clip is not None and clip.status is ContentStatus.generating:
            continue
        scene.motion_prompt = answer.motion_prompt.strip()
        # M27: the place's sounds, for a generated ambience (M31); never sent to the video.
        scene.ambience_prompt = answer.ambience_prompt.strip()
        # M33 Q6: the shot's last frame (applies to the next end frame).
        if uses_end_frame(scene) and answer.end_state.strip():
            scene.end_state = answer.end_state.strip()
        if clip is not None:
            apply_motion_prompt_edit(project, scene)
    if job.payload.get("start_clip"):
        # M36: the scene's clip was waiting for this prompt (clips started early).
        from app.services.auto_clips import start_ready_clips

        await start_ready_clips(
            session,
            project,
            [scene for scene in project.scenes if scene.id in written],
            context,
        )
