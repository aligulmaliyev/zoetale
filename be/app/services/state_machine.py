"""The only place that writes status columns (CLAUDE.md §5).

Functions here mutate already-loaded ORM objects and never commit; the caller owns the
transaction. A `Project` must be loaded with its scenes (their assets, lines, and
character links), its cast, and its renders (the relationships are `selectin`, so
`session.get(Project, id)` is enough). Series-level changes (characters and their design
views) take a `SeriesScope`: the series with every episode in progress, all locked.
"""

import dataclasses
import logging
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from app.db.enums import (
    TURNAROUND_VIEWS,
    ApiKeyStatus,
    CharacterView,
    ContentStatus,
    DesignedVoiceStatus,
    EmailStatus,
    EndFrameMode,
    ImageKind,
    JobStatus,
    ProjectStage,
    SubscriptionStatus,
    UserStatus,
    VideoProviderName,
    VoiceSuggestionStatus,
)
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    CompilationRenderAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.billing import Subscription
from app.db.models.character import Character
from app.db.models.compilation import Compilation
from app.db.models.designed_voice import DesignedVoice
from app.db.models.dialogue_line import DialogueLine
from app.db.models.email import EmailMessage
from app.db.models.job import Job
from app.db.models.music_track import MusicTrack
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.short import ShortVideo
from app.db.models.user import User
from app.db.models.user_api_key import UserApiKey
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import InvalidTransitionError

CONTENT_TRANSITIONS: dict[ContentStatus, frozenset[ContentStatus]] = {
    ContentStatus.draft: frozenset({ContentStatus.generating}),
    ContentStatus.generating: frozenset({ContentStatus.pending_approval, ContentStatus.failed}),
    ContentStatus.failed: frozenset({ContentStatus.generating}),
    ContentStatus.pending_approval: frozenset(
        {ContentStatus.approved, ContentStatus.generating, ContentStatus.draft}
    ),
    ContentStatus.approved: frozenset({ContentStatus.draft, ContentStatus.generating}),
}

# Only a scene's script_status may use approved -> pending_approval (its narration was edited).
logger = logging.getLogger(__name__)

SCRIPT_ONLY_TRANSITIONS: frozenset[tuple[ContentStatus, ContentStatus]] = frozenset(
    {(ContentStatus.approved, ContentStatus.pending_approval)}
)

# Only restoring an older asset version may use draft -> pending_approval: its file already
# exists, so it goes straight back to review (see set_restored_asset_status).
RESTORE_ONLY_TRANSITIONS: frozenset[tuple[ContentStatus, ContentStatus]] = frozenset(
    {(ContentStatus.draft, ContentStatus.pending_approval)}
)

JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    # M36: a queued job may be cancelled (it fails with "Cancelled").
    JobStatus.queued: frozenset({JobStatus.running, JobStatus.failed}),
    JobStatus.running: frozenset({JobStatus.succeeded, JobStatus.failed, JobStatus.queued}),
    JobStatus.succeeded: frozenset(),
    JobStatus.failed: frozenset(),
}

# A Voice Design voice: a candidate is used or released; a voice nobody uses is released;
# a released voice is deleted on Google, or used again (its ID typed back) until then.
DESIGNED_VOICE_TRANSITIONS: dict[DesignedVoiceStatus, frozenset[DesignedVoiceStatus]] = {
    DesignedVoiceStatus.candidate: frozenset(
        {DesignedVoiceStatus.in_use, DesignedVoiceStatus.released}
    ),
    DesignedVoiceStatus.in_use: frozenset({DesignedVoiceStatus.released}),
    DesignedVoiceStatus.released: frozenset(
        {DesignedVoiceStatus.deleted, DesignedVoiceStatus.in_use}
    ),
    DesignedVoiceStatus.deleted: frozenset(),
}

USER_TRANSITIONS: dict[UserStatus, frozenset[UserStatus]] = {
    UserStatus.active: frozenset({UserStatus.disabled, UserStatus.deleting}),
    UserStatus.disabled: frozenset({UserStatus.active, UserStatus.deleting}),
    UserStatus.deleting: frozenset(),
}

# A retiring key is never made active again: a key is saved anew as a new row.
API_KEY_TRANSITIONS: dict[ApiKeyStatus, frozenset[ApiKeyStatus]] = {
    ApiKeyStatus.active: frozenset({ApiKeyStatus.retiring}),
    ApiKeyStatus.retiring: frozenset(),
}

VOICE_SUGGESTION_TRANSITIONS: dict[VoiceSuggestionStatus, frozenset[VoiceSuggestionStatus]] = {
    VoiceSuggestionStatus.open: frozenset(
        {VoiceSuggestionStatus.used, VoiceSuggestionStatus.discarded}
    ),
    VoiceSuggestionStatus.used: frozenset(),
    VoiceSuggestionStatus.discarded: frozenset(),
}

# The same for narration projects and episodes (characters are prepared at series level).
STAGE_ORDER: tuple[ProjectStage, ...] = (
    ProjectStage.script,
    ProjectStage.storyboard,
    ProjectStage.voiceover,
    ProjectStage.animation,
    ProjectStage.render,
    ProjectStage.completed,
)

# Statuses that invalidation moves to draft; draft and failed are left untouched.
_INVALIDATABLE_STATUSES = frozenset({ContentStatus.approved, ContentStatus.pending_approval})

InvalidatedItemType = Literal[
    "scene_script",
    "image",
    "audio",
    "render",
    "project_stage",
    "character_design",
    "line_audio",
    "character",
    "clip",
    "compilation_render",
    # M33 Q6: a scene's end-frame image.
    "end_frame",
]
Asset = (
    ImageAsset
    | AudioAsset
    | RenderAsset
    | CharacterDesignAsset
    | LineAudioAsset
    | VideoClipAsset
    | CompilationRenderAsset
)
# Speech that a voice change makes stale: scene audio (narration) or line audio (cartoon).
SpeechAsset = AudioAsset | LineAudioAsset


# The `reference_snapshot` entry of a lip-sync clip's speech (M25).
DRIVING_AUDIO = "driving_audio"
# M33 Q6: the `reference_snapshot` entry of the end frame an AI clip ends on.
END_FRAME = "end_frame"
# The clips an end frame applies to: the AI clip engines (the placeholder stands in for
# Wan; old Veo clips were AI clips too).
AI_CLIP_PROVIDERS = frozenset(
    {VideoProviderName.runpod_wan, VideoProviderName.placeholder, VideoProviderName.gemini}
)
# The `reference_snapshot` entry of a lip-sync clip with several characters (M26): each
# voice's character and box, in order (`{"type", "image_id", "speakers": [...]}`).
SPEAKER_REGIONS = "speaker_regions"


class InvalidationReason(StrEnum):
    narration_edited = "narration_edited"
    image_prompt_edited = "image_prompt_edited"
    scenes_changed = "scenes_changed"
    image_changed = "image_changed"
    audio_changed = "audio_changed"
    upstream_incomplete = "upstream_incomplete"
    # A voice, voice style, or narration style changed.
    voice_changed = "voice_changed"
    line_edited = "line_edited"
    line_style_edited = "line_style_edited"
    lines_changed = "lines_changed"
    scene_characters_edited = "scene_characters_edited"
    character_visual_edited = "character_visual_edited"
    # A character's main design or a turnaround view left `approved`.
    character_design_changed = "character_design_changed"
    character_renamed = "character_renamed"
    # A completed episode was reopened and this no longer matches what it would be made from.
    changed_since_completed = "changed_since_completed"
    motion_prompt_edited = "motion_prompt_edited"
    # A scene's clip left `approved` (the render is made from clips).
    clip_changed = "clip_changed"
    # The scene's new audio is longer than its clip's plan covers.
    audio_duration_changed = "audio_duration_changed"
    # An episode of a compilation left `completed` (or was deleted).
    episode_changed = "episode_changed"
    # A compilation's episodes, their order, or its title cards changed.
    compilation_edited = "compilation_edited"
    # A scene's ambient layer changed: kept / dropped, or restored on its clip.
    ambience_changed = "ambience_changed"
    # The music an episode plays changed (the series' defaults, or its own choice).
    music_changed = "music_changed"
    # The character regions a lip-sync clip routes its voices with changed (M26).
    regions_changed = "regions_changed"
    # M33: a recurring subject the scene shows changed, or the scene's subjects changed.
    subject_changed = "subject_changed"
    # M33 Q6: the end frame an AI clip ends on changed, or the scene's option switched.
    end_frame_changed = "end_frame_changed"
    # M34b: how a narration project draws a library character it shows changed.
    cast_look_changed = "cast_look_changed"
    # M37: a narration cast member was replaced by another library character.
    cast_replaced = "cast_replaced"
    # M36: an entry of the pronunciation list that a speech's text contains changed.
    pronunciation_changed = "pronunciation_changed"
    # Release 1.9: whether the scene's image may show a crowd far in the background changed.
    background_crowd_changed = "background_crowd_changed"


@dataclass(frozen=True)
class Invalidation:
    """One item that became stale (or changed on its own), so the UI can show what and why.

    `project_id` names the episode an item belongs to when a series-level change touched
    several; `details` carries extra facts (a voice replacement: the character's name and
    both voices).
    """

    item_type: InvalidatedItemType
    item_id: str
    reason: InvalidationReason
    project_id: str | None = None
    details: dict[str, str] | None = None

    def __post_init__(self) -> None:
        # M36: every invalidation leaves a trace (with the request's project and scene in
        # the log context), so an unexpected one can be followed back to its cause.
        logger.info(
            "Invalidated %s %s: %s%s",
            self.item_type,
            self.item_id,
            self.reason,
            f" (project {self.project_id})" if self.project_id else "",
        )


@dataclass
class SeriesScope:
    """A series with every episode in progress (stage not `completed`), all locked; M34, a
    library with the narration projects in progress that cast one of its characters.

    Completed episodes (and narration projects) are frozen: a series-level change never
    touches them (§5).
    """

    series: Series
    episodes: list[Project] = field(default_factory=list)
    narration_projects: list[Project] = field(default_factory=list)

    def episodes_with(self, character_id: uuid.UUID) -> list[Project]:
        """The episodes in progress whose cast includes the character."""
        return [
            episode
            for episode in self.episodes
            if any(link.character_id == character_id for link in episode.cast_links)
        ]

    def projects_showing(self, character_id: uuid.UUID) -> list[Project]:
        """The projects in progress whose images may show the character: the episodes
        with it, and (M34, a library character) the narration projects casting it. Its
        look reaches both; its voice and name only episodes."""
        return self.episodes_with(character_id) + [
            project
            for project in self.narration_projects
            if any(link.character_id == character_id for link in project.library_cast_links)
        ]

    def character_of(self, asset: CharacterDesignAsset) -> Character | None:
        """The character whose current design `asset` is (or that owns it by id)."""
        return next(
            (
                item
                for item in self.series.characters
                if any(design is asset for design in item.current_designs)
                or item.id == asset.character_id
            ),
            None,
        )


# A compilation render changes within its compilation: nothing depends on it.
type StatusScope = Project | SeriesScope | Compilation


def in_episode(project: Project, invalidations: Iterable[Invalidation]) -> list[Invalidation]:
    """Tag invalidations with the episode they belong to."""
    return [
        dataclasses.replace(item, project_id=str(project.id)) if item.project_id is None else item
        for item in invalidations
    ]


# --- Pure transition checks -------------------------------------------------------------


def check_content_transition(
    current: ContentStatus,
    target: ContentStatus,
    *,
    is_scene_script: bool = False,
    is_restore: bool = False,
) -> None:
    if target in CONTENT_TRANSITIONS[current]:
        return
    if is_scene_script and (current, target) in SCRIPT_ONLY_TRANSITIONS:
        return
    if is_restore and (current, target) in RESTORE_ONLY_TRANSITIONS:
        return
    raise InvalidTransitionError(
        f"Cannot change status from '{current}' to '{target}'.",
        details={"from": current.value, "to": target.value},
    )


def check_job_transition(current: JobStatus, target: JobStatus) -> None:
    if target not in JOB_TRANSITIONS[current]:
        raise InvalidTransitionError(
            f"Cannot change job status from '{current}' to '{target}'.",
            details={"from": current.value, "to": target.value},
        )


# --- Status setters ---------------------------------------------------------------------


def set_job_status(job: Job, target: JobStatus) -> None:
    check_job_transition(job.status, target)
    job.status = target


def set_designed_voice_status(
    voice: DesignedVoice, target: DesignedVoiceStatus, *, now: datetime
) -> None:
    """Move a designed voice along; `released_at` / `deleted_at` record when."""
    if target not in DESIGNED_VOICE_TRANSITIONS[voice.status]:
        raise InvalidTransitionError(
            f"Cannot change designed voice status from '{voice.status}' to '{target}'.",
            details={"from": voice.status.value, "to": target.value},
        )
    voice.status = target
    if target is DesignedVoiceStatus.released:
        voice.released_at = now
    elif target is DesignedVoiceStatus.in_use:
        voice.released_at = None
    elif target is DesignedVoiceStatus.deleted:
        voice.deleted_at = now


def set_user_status(user: User, target: UserStatus) -> None:
    """Disable, re-enable, or start deleting a user (deleting is final)."""
    if target not in USER_TRANSITIONS[user.status]:
        raise InvalidTransitionError(
            f"Cannot change user status from '{user.status}' to '{target}'.",
            details={"from": user.status.value, "to": target.value},
        )
    user.status = target


def set_api_key_status(key: UserApiKey, target: ApiKeyStatus, *, now: datetime) -> None:
    """Retire a user's key (replaced or removed); `retired_at` records when."""
    if target not in API_KEY_TRANSITIONS[key.status]:
        raise InvalidTransitionError(
            f"Cannot change API key status from '{key.status}' to '{target}'.",
            details={"from": key.status.value, "to": target.value},
        )
    key.status = target
    key.retired_at = now


def set_voice_suggestion_status(suggestion: VoiceSuggestion, target: VoiceSuggestionStatus) -> None:
    """Close an open suggestion: the user picked it (`used`) or not (`discarded`)."""
    if target not in VOICE_SUGGESTION_TRANSITIONS[suggestion.status]:
        raise InvalidTransitionError(
            f"Cannot change voice suggestion status from '{suggestion.status}' to '{target}'.",
            details={"from": suggestion.status.value, "to": target.value},
        )
    suggestion.status = target


def set_script_status(project: Project, scene: Scene, target: ContentStatus) -> list[Invalidation]:
    check_content_transition(scene.script_status, target, is_scene_script=True)
    scene.script_status = target
    return _move_stage_back_if_incomplete(project)


def set_asset_status(scope: StatusScope, asset: Asset, target: ContentStatus) -> list[Invalidation]:
    """Change an asset status, cascading to what depends on it and the project stage.

    A scene image, scene audio, line audio, or clip leaving `approved` makes the render
    draft; a scene image leaving `approved` also makes the scene's clip draft (the clip
    starts from it). A character's main design leaving `approved` makes its turnaround
    views draft; any of its design views leaving `approved` makes the images of the scenes
    it appears in (in episodes in progress) draft. Design views need a `SeriesScope`,
    compilation renders their `Compilation` (nothing depends on them), everything else
    the `Project` it belongs to.
    """
    was_approved = asset.status is ContentStatus.approved
    check_content_transition(asset.status, target)
    asset.status = target
    if isinstance(asset, CompilationRenderAsset):
        return []

    invalidations: list[Invalidation] = []
    is_leaving_approved = was_approved and target is not ContentStatus.approved
    if isinstance(asset, CharacterDesignAsset):
        if is_leaving_approved and asset.is_current:
            invalidations += _design_left_approved(_series_scope(scope), asset)
        return invalidations
    project = _project(scope)
    if is_leaving_approved and asset.is_current:
        if isinstance(asset, ImageAsset) and asset.kind is ImageKind.end_frame:
            # M33 Q6: only a clip made with it ends on it.
            invalidations += _invalidate_end_frame_clip(project, _scene_of_image(project, asset))
        elif isinstance(asset, ImageAsset):
            scene = _scene_of_image(project, asset)
            # The render first, so it carries the image's reason rather than the clip's.
            invalidations += _invalidate_current_render(project, InvalidationReason.image_changed)
            invalidations += _invalidate_scene_clip(
                project, scene, InvalidationReason.image_changed
            )
            # M33 Q6: the end frame is an edit of this image.
            invalidations += _invalidate_end_frame(project, scene)
        elif isinstance(asset, AudioAsset | LineAudioAsset):
            invalidations += _invalidate_current_render(project, InvalidationReason.audio_changed)
        elif isinstance(asset, VideoClipAsset):
            invalidations += _invalidate_current_render(project, InvalidationReason.clip_changed)
    return invalidations + _move_stage_back_if_incomplete(project)


def _scene_of_image(project: Project, image: ImageAsset) -> Scene | None:
    return next((scene for scene in project.scenes if scene.id == image.scene_id), None)


def _invalidate_scene_clip(
    project: Project, scene: Scene | None, reason: InvalidationReason
) -> list[Invalidation]:
    """The scene's current clip goes to draft (approved / pending_approval only)."""
    clip = scene.current_clip if scene is not None else None
    if clip is None or clip.status not in _INVALIDATABLE_STATUSES:
        return []
    return [
        Invalidation("clip", str(clip.id), reason),
        *set_asset_status(project, clip, ContentStatus.draft),
    ]


def clip_end_frame_id(clip: VideoClipAsset | None) -> str | None:
    """M33 Q6: the end frame the clip was made to end on (None: none)."""
    if clip is None:
        return None
    return next(
        (str(item["id"]) for item in clip.reference_snapshot if item.get("type") == END_FRAME),
        None,
    )


def uses_end_frame(scene: Scene) -> bool:
    """M33 Q6: the scene's next AI clip ends on its end frame."""
    return scene.end_frame is EndFrameMode.on


def check_end_frame_not_generating(scene: Scene) -> None:
    """409 while the scene's end frame is being made: it would finish from a stale image."""
    end_frame = scene.current_end_frame
    if end_frame is not None and end_frame.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The scene's end frame is being generated; wait until it finishes.",
            details={"scene_id": str(scene.id), "asset_id": str(end_frame.id)},
        )


def _invalidate_end_frame(project: Project, scene: Scene | None) -> list[Invalidation]:
    """The scene image left `approved`: its end frame (an edit of it) goes to draft."""
    if scene is None:
        return []
    check_end_frame_not_generating(scene)
    end_frame = scene.current_end_frame
    if end_frame is None or end_frame.status not in _INVALIDATABLE_STATUSES:
        return []
    return [
        Invalidation("end_frame", str(end_frame.id), InvalidationReason.image_changed),
        *set_asset_status(project, end_frame, ContentStatus.draft),
    ]


def _invalidate_end_frame_clip(project: Project, scene: Scene | None) -> list[Invalidation]:
    """The end frame left `approved`: a clip made to end on it goes to draft."""
    if scene is None or clip_end_frame_id(scene.current_clip) is None:
        return []
    return _invalidate_scene_clip(project, scene, InvalidationReason.end_frame_changed)


def apply_end_frame_switch(project: Project, scene: Scene) -> list[Invalidation]:
    """M33 Q6: the scene's end-frame option changed: its AI clip, made with or without an
    end frame, goes to draft. 409 while the clip or the render is generating."""
    check_scenes_can_change(project)
    check_clip_not_generating(scene)
    clip = scene.current_clip
    if clip is None or clip.provider not in AI_CLIP_PROVIDERS:
        return []
    return _invalidate_scene_clip(
        project, scene, InvalidationReason.end_frame_changed
    ) + _move_stage_back_if_incomplete(project)


def _project(scope: StatusScope) -> Project:
    if not isinstance(scope, Project):
        raise TypeError("Scene, line, and render assets change within their project.")
    return scope


def _series_scope(scope: StatusScope) -> SeriesScope:
    if not isinstance(scope, SeriesScope):
        raise TypeError("Character design views change within their series scope.")
    return scope


def _design_left_approved(scope: SeriesScope, asset: CharacterDesignAsset) -> list[Invalidation]:
    character = scope.character_of(asset)
    if character is None:
        return []
    invalidations: list[Invalidation] = []
    if asset.view is CharacterView.main:
        for view in TURNAROUND_VIEWS:
            turnaround = character.current_design(view)
            if turnaround is not None and turnaround.status in _INVALIDATABLE_STATUSES:
                invalidations.append(
                    Invalidation(
                        "character_design",
                        str(turnaround.id),
                        InvalidationReason.character_design_changed,
                    )
                )
                invalidations += set_asset_status(scope, turnaround, ContentStatus.draft)
    return invalidations + _invalidate_character_scenes(
        scope, character, InvalidationReason.character_design_changed
    )


def _invalidate_character_scenes(
    scope: SeriesScope, character: Character, reason: InvalidationReason
) -> list[Invalidation]:
    """The images of the scenes showing the character, in every episode in progress (M34:
    and every narration project in progress that casts it)."""
    invalidations: list[Invalidation] = []
    for episode in scope.projects_showing(character.id):
        invalidations += in_episode(
            episode,
            _invalidate_scene_images(episode, scenes_with_character(episode, character.id), reason)
            + _move_stage_back_if_incomplete(episode),
        )
    return invalidations


def set_restored_asset_status(scope: StatusScope, asset: Asset) -> list[Invalidation]:
    """An older version made current again goes back to review (draft -> pending_approval).

    The caller has already made it the current version; approval is never restored with it.
    """
    check_content_transition(asset.status, ContentStatus.pending_approval, is_restore=True)
    asset.status = ContentStatus.pending_approval
    if isinstance(scope, Project):
        return _move_stage_back_if_incomplete(scope)
    return []


# --- Invalidation -----------------------------------------------------------------------


def apply_scene_edit(
    project: Project,
    scene: Scene,
    *,
    is_narration_changed: bool,
    is_image_prompt_changed: bool,
    is_characters_changed: bool = False,
) -> list[Invalidation]:
    """Mark what a scene edit made stale.

    Narration is script text: the script goes back to review and the current audio to
    draft. The image prompt and the characters in the image (cartoon) are storyboard
    inputs: only the current image goes to draft; the script stays approved. Raises
    InvalidTransitionError (and changes nothing) if an affected asset or the current
    render is generating.
    """
    if not (is_narration_changed or is_image_prompt_changed or is_characters_changed):
        return []
    check_scenes_can_change(project)

    affected: list[tuple[ImageAsset | AudioAsset, InvalidatedItemType, InvalidationReason]] = []
    if is_narration_changed and scene.current_audio is not None:
        affected.append((scene.current_audio, "audio", InvalidationReason.narration_edited))
    if scene.current_image is not None:
        if is_image_prompt_changed:
            affected.append((scene.current_image, "image", InvalidationReason.image_prompt_edited))
        elif is_characters_changed:
            affected.append(
                (scene.current_image, "image", InvalidationReason.scene_characters_edited)
            )

    for asset, item_type, _ in affected:
        if asset.status is ContentStatus.generating:
            raise InvalidTransitionError(
                f"The scene's {item_type} is being generated; wait until it finishes to edit.",
                details={"scene_id": str(scene.id), "asset_id": str(asset.id)},
            )
    if is_image_prompt_changed or is_characters_changed:
        check_clip_not_generating(scene)
    if is_narration_changed:
        check_driven_clip_not_generating(scene)

    invalidations: list[Invalidation] = []
    if is_narration_changed and scene.script_status is ContentStatus.approved:
        check_content_transition(
            scene.script_status, ContentStatus.pending_approval, is_scene_script=True
        )
        scene.script_status = ContentStatus.pending_approval
        invalidations.append(
            Invalidation("scene_script", str(scene.id), InvalidationReason.narration_edited)
        )

    for asset, item_type, asset_reason in affected:
        if asset.status in _INVALIDATABLE_STATUSES:
            invalidations.append(Invalidation(item_type, str(asset.id), asset_reason))
            invalidations += set_asset_status(project, asset, ContentStatus.draft)

    return invalidations + _move_stage_back_if_incomplete(project)


def apply_subject_change(project: Project, scenes: Sequence[Scene]) -> list[Invalidation]:
    """M33: a recurring subject these scenes show changed (its name or description, or it
    was deleted), or their subjects changed (`apply_scene_images_change`)."""
    return apply_scene_images_change(project, scenes, InvalidationReason.subject_changed)


def apply_scene_images_change(
    project: Project, scenes: Sequence[Scene], reason: InvalidationReason
) -> list[Invalidation]:
    """Something these scenes' images are drawn from changed: their current images go to
    draft (and with them their clips and the render). Raises InvalidTransitionError (and
    changes nothing) while one of those images, their clips, or the render is generating."""
    if not scenes:
        return []
    check_scenes_can_change(project)
    for scene in scenes:
        image = scene.current_image
        if image is not None and image.status is ContentStatus.generating:
            raise InvalidTransitionError(
                "The scene's image is being generated; wait until it finishes to edit.",
                details={"scene_id": str(scene.id), "asset_id": str(image.id)},
            )
        check_clip_not_generating(scene)
    invalidations: list[Invalidation] = []
    for scene in scenes:
        image = scene.current_image
        if image is not None and image.status in _INVALIDATABLE_STATUSES:
            invalidations.append(Invalidation("image", str(image.id), reason))
            invalidations += set_asset_status(project, image, ContentStatus.draft)
    return invalidations + _move_stage_back_if_incomplete(project)


def apply_motion_prompt_edit(project: Project, scene: Scene) -> list[Invalidation]:
    """The scene's motion prompt changed: only its current clip goes to draft. 409 while
    the clip or the render is generating."""
    check_scenes_can_change(project)
    check_clip_not_generating(scene)
    return _invalidate_scene_clip(
        project, scene, InvalidationReason.motion_prompt_edited
    ) + _move_stage_back_if_incomplete(project)


def apply_audio_duration_change(project: Project, scene: Scene) -> list[Invalidation]:
    """The scene's approved audio no longer fits its clip's plan: the clip goes to draft."""
    return _invalidate_scene_clip(
        project, scene, InvalidationReason.audio_duration_changed
    ) + _move_stage_back_if_incomplete(project)


def apply_render_audio_duration_change(project: Project) -> list[Invalidation]:
    """A stored speech length was wrong (fix/mp3-duration repair): the render, which cut the
    speech to it, goes to draft. 409 while it is generating (and for a completed episode)."""
    check_scenes_can_change(project)
    return _invalidate_current_render(
        project, InvalidationReason.audio_duration_changed
    ) + _move_stage_back_if_incomplete(project)


def apply_ambience_change(project: Project) -> list[Invalidation]:
    """A scene's ambient layer changed (kept / dropped, or restored on its clip): only the
    render goes to draft; the clip stays. 409 while the render is generating (and for a
    completed episode)."""
    check_scenes_can_change(project)
    return _invalidate_current_render(
        project, InvalidationReason.ambience_changed
    ) + _move_stage_back_if_incomplete(project)


def set_music_track_status(track: MusicTrack, target: ContentStatus) -> None:
    """A music track: draft -> generating (upload checked, or generation) -> pending_approval
    -> approved, or failed. Nothing depends on a track's status: an episode only plays
    approved tracks, and an approved track never leaves `approved`."""
    check_content_transition(track.status, target)
    track.status = target


def set_short_status(short: ShortVideo, target: ContentStatus) -> None:
    """A vertical short: draft -> generating -> pending_approval (ready), or failed.
    Nothing depends on it."""
    check_content_transition(short.status, target)
    short.status = target


def apply_episode_music_change(project: Project) -> list[Invalidation]:
    """What an episode plays for music changed: its render goes to draft. 409 while the
    render is generating (and for a completed episode)."""
    check_scenes_can_change(project)
    return _invalidate_current_render(
        project, InvalidationReason.music_changed
    ) + _move_stage_back_if_incomplete(project)


def apply_series_music_change(
    scope: SeriesScope, episodes: Sequence[Project]
) -> list[Invalidation]:
    """The series' default music changed: the renders of `episodes` (in progress, and
    affected) go to draft. Checks every episode before changing any."""
    for episode in episodes:
        check_scenes_can_change(episode)
    invalidations: list[Invalidation] = []
    for episode in episodes:
        invalidations += in_episode(episode, apply_episode_music_change(episode))
    return invalidations


def check_clip_not_generating(scene: Scene) -> None:
    """Raise while the scene's clip is generating: it would finish from stale inputs."""
    clip = scene.current_clip
    if clip is not None and clip.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The scene's clip is being generated; wait until it finishes.",
            details={"scene_id": str(scene.id), "clip_id": str(clip.id)},
        )


def is_audio_driven(clip: VideoClipAsset | None) -> bool:
    """A lip-sync clip (M25): made from the scene's speech, recorded in its snapshot."""
    return clip is not None and any(
        item.get("type") == DRIVING_AUDIO for item in clip.reference_snapshot
    )


def speech_audio_ids(project: Project, scene: Scene) -> list[str | None]:
    """The scene's current speech, in order: its voiceover, or its lines' audio."""
    assets = (
        [line.current_audio for line in scene.lines]
        if project.is_cartoon
        else [scene.current_audio]
    )
    return [str(asset.id) if asset is not None else None for asset in assets]


def driving_audio_ids(clip: VideoClipAsset) -> list[str | None]:
    return [item.get("id") for item in clip.reference_snapshot if item.get("type") == DRIVING_AUDIO]


def is_driven_by_current_speech(project: Project, scene: Scene, clip: VideoClipAsset) -> bool:
    """A lip-sync clip fits only the very speech it was made from (its lips follow it)."""
    return driving_audio_ids(clip) == speech_audio_ids(project, scene)


def check_driven_clip_not_generating(scene: Scene) -> None:
    """409 while the scene's lip-sync clip is generating: it is being made from this
    speech (M25)."""
    if is_audio_driven(scene.current_clip):
        check_clip_not_generating(scene)


def apply_driving_audio_change(project: Project, scene: Scene) -> list[Invalidation]:
    """The scene's speech is no longer what its lip-sync clip was made from (M25): the clip
    goes to draft, even when the length still fits."""
    return _invalidate_scene_clip(
        project, scene, InvalidationReason.audio_changed
    ) + _move_stage_back_if_incomplete(project)


def clip_speaker_regions(clip: VideoClipAsset | None) -> list[dict[str, Any]] | None:
    """The voices and boxes a lip-sync clip with several characters was made with (M26);
    None for any other clip."""
    if clip is None:
        return None
    for item in clip.reference_snapshot:
        if item.get("type") == SPEAKER_REGIONS:
            speakers: Any = item.get("speakers")
            return list(speakers) if isinstance(speakers, list) else []
    return None


def apply_regions_change(
    project: Project, scene: Scene, speakers_now: list[dict[str, Any]]
) -> list[Invalidation]:
    """The current image's character regions changed (M26): a lip-sync clip whose voices
    were routed with other boxes goes to draft. A clip of one character ignores regions."""
    made_with = clip_speaker_regions(scene.current_clip)
    if made_with is None or made_with == speakers_now:
        return []
    return _invalidate_scene_clip(
        project, scene, InvalidationReason.regions_changed
    ) + _move_stage_back_if_incomplete(project)


def apply_line_edit(
    project: Project,
    scene: Scene,
    line: DialogueLine,
    *,
    is_text_changed: bool,
    is_speaker_changed: bool,
    is_style_changed: bool,
) -> list[Invalidation]:
    """Mark what editing a dialogue line made stale.

    Text and speaker are script: the scene script goes back to review and the line audio
    to draft. The style is a voiceover input: only the line audio goes to draft. Raises
    InvalidTransitionError (and changes nothing) if the line audio or the render is
    generating.
    """
    is_script_changed = is_text_changed or is_speaker_changed
    if not (is_script_changed or is_style_changed):
        return []
    check_scenes_can_change(project)
    audio = line.current_audio
    _check_not_generating([audio] if audio is not None else [], "line audio")
    check_driven_clip_not_generating(scene)

    invalidations: list[Invalidation] = []
    if is_script_changed:
        invalidations += _script_back_to_review(scene, InvalidationReason.line_edited)
    if audio is not None and audio.status in _INVALIDATABLE_STATUSES:
        reason = (
            InvalidationReason.line_edited
            if is_script_changed
            else InvalidationReason.line_style_edited
        )
        invalidations.append(Invalidation("line_audio", str(audio.id), reason))
        invalidations += set_asset_status(project, audio, ContentStatus.draft)
    return invalidations + _move_stage_back_if_incomplete(project)


def apply_lines_changed(project: Project, scene: Scene) -> list[Invalidation]:
    """Call after adding, deleting, or reordering a scene's lines.

    The dialogue is script: the scene script goes back to review, and the render (which
    assembles the dialogue) goes to draft. Call check_scenes_can_change() before mutating.
    """
    check_scenes_can_change(project)
    check_driven_clip_not_generating(scene)
    # A lip-sync clip (M25) follows the lines at their offsets: it no longer fits.
    driven_clip = (
        _invalidate_scene_clip(project, scene, InvalidationReason.lines_changed)
        if is_audio_driven(scene.current_clip)
        else []
    )
    return (
        _script_back_to_review(scene, InvalidationReason.lines_changed)
        + driven_clip
        + _invalidate_current_render(project, InvalidationReason.lines_changed)
        + _move_stage_back_if_incomplete(project)
    )


def apply_voice_change(
    project: Project,
    audio_assets: Iterable[SpeechAsset | None],
    reason: InvalidationReason = InvalidationReason.voice_changed,
) -> list[Invalidation]:
    """A voice, voice style, narration style, or TTS provider changed: the speech made
    with it goes to draft (approved / pending_approval only).

    `audio_assets` are the current audio of everything that voice speaks. Raises
    InvalidTransitionError (and changes nothing) if any of it or the render is generating.
    """
    assets = [asset for asset in audio_assets if asset is not None]
    check_scenes_can_change(project)
    _check_not_generating(assets, "audio")

    invalidations: list[Invalidation] = []
    for asset in assets:
        if asset.status in _INVALIDATABLE_STATUSES:
            item_type: InvalidatedItemType = (
                "audio" if isinstance(asset, AudioAsset) else "line_audio"
            )
            invalidations.append(Invalidation(item_type, str(asset.id), reason))
            invalidations += set_asset_status(project, asset, ContentStatus.draft)
    return invalidations + _move_stage_back_if_incomplete(project)


def apply_character_edit(
    scope: SeriesScope,
    character: Character,
    *,
    is_visual_changed: bool,
    is_voice_changed: bool,
    is_name_changed: bool,
) -> list[Invalidation]:
    """Mark what editing a series character made stale, in the episodes in progress.

    - Visual description: the images of the scenes it appears in go to draft (they were
      drawn from the old look), then its main design (and with it the turnaround).
    - Voice or voice style: the audio of all its lines goes to draft.
    - Name: the render goes to draft (subtitles show the speaker's name).
    Raises InvalidTransitionError (and changes nothing) if an affected asset or an
    affected episode's render is generating.
    """
    if not (is_visual_changed or is_voice_changed or is_name_changed):
        return []
    episodes = scope.episodes_with(character.id)
    for episode in episodes:
        check_scenes_can_change(episode)
    if is_visual_changed:
        check_character_design_can_change(scope, character, CharacterView.main)
    line_audio = {
        episode.id: [line.current_audio for line in lines_of_character(episode, character.id)]
        for episode in episodes
    }
    if is_voice_changed:
        _check_not_generating(
            [audio for assets in line_audio.values() for audio in assets if audio is not None],
            "audio",
        )

    invalidations: list[Invalidation] = []
    if is_visual_changed:
        # Scenes first, so they carry this reason rather than the design cascade's.
        invalidations += _invalidate_character_scenes(
            scope, character, InvalidationReason.character_visual_edited
        )
        main = character.current_design(CharacterView.main)
        if main is not None and main.status in _INVALIDATABLE_STATUSES:
            invalidations.append(
                Invalidation(
                    "character_design", str(main.id), InvalidationReason.character_visual_edited
                )
            )
            invalidations += set_asset_status(scope, main, ContentStatus.draft)
    for episode in episodes:
        changed: list[Invalidation] = []
        if is_voice_changed:
            changed += apply_voice_change(episode, line_audio[episode.id])
        if is_name_changed:
            changed += _invalidate_current_render(
                episode, InvalidationReason.character_renamed
            ) + _move_stage_back_if_incomplete(episode)
        invalidations += in_episode(episode, changed)
    return invalidations


def apply_series_voice_change(
    scope: SeriesScope,
    audio_by_episode: Mapping[uuid.UUID, Sequence[SpeechAsset | None]],
    reason: InvalidationReason = InvalidationReason.voice_changed,
) -> list[Invalidation]:
    """The series' narrator voice, narration style, or TTS provider changed: the speech
    made with it goes to draft in every episode in progress. Checks every episode before
    changing any (409 while affected audio or a render is generating)."""
    for episode in scope.episodes:
        assets = [asset for asset in audio_by_episode.get(episode.id, []) if asset is not None]
        if assets:
            check_scenes_can_change(episode)
            _check_not_generating(assets, "audio")
    invalidations: list[Invalidation] = []
    for episode in scope.episodes:
        speech = audio_by_episode.get(episode.id, [])
        if any(asset is not None for asset in speech):
            invalidations += in_episode(episode, apply_voice_change(episode, speech, reason))
    return invalidations


def check_character_design_can_change(
    scope: SeriesScope, character: Character, view: CharacterView
) -> None:
    """Raise while a new or restored version of `view` would make something stale as it
    finishes: an image of a scene showing the character (in an episode in progress) is
    generating, an affected episode's render is generating, or (for the main design) a
    turnaround view is generating. M34: the narration projects in progress that cast a
    library character count as its episodes."""
    images: list[ImageAsset | CharacterDesignAsset] = []
    for episode in scope.projects_showing(character.id):
        check_scenes_can_change(episode)
        images += [
            scene.current_image
            for scene in scenes_with_character(episode, character.id)
            if scene.current_image is not None
        ]
    if view is CharacterView.main:
        images += [
            asset
            for turnaround_view in TURNAROUND_VIEWS
            if (asset := character.current_design(turnaround_view)) is not None
        ]
    _check_not_generating(images, "image")


def apply_reopen(
    project: Project, stale_assets: Sequence[ImageAsset | LineAudioAsset | VideoClipAsset]
) -> list[Invalidation]:
    """Reopen a completed episode: `stale_assets` no longer match what they would be made
    from now and go to draft, the render goes to draft, and the stage moves back."""
    if project.stage is not ProjectStage.completed:
        raise InvalidTransitionError(
            "Only a completed episode can be reopened.", {"stage": project.stage.value}
        )
    reason = InvalidationReason.changed_since_completed
    invalidations: list[Invalidation] = []
    for asset in stale_assets:
        if asset.status in _INVALIDATABLE_STATUSES:
            item_type: InvalidatedItemType = (
                "image"
                if isinstance(asset, ImageAsset)
                else "clip"
                if isinstance(asset, VideoClipAsset)
                else "line_audio"
            )
            invalidations.append(Invalidation(item_type, str(asset.id), reason))
            invalidations += set_asset_status(project, asset, ContentStatus.draft)
    invalidations += _invalidate_current_render(project, reason)
    return invalidations + _move_stage_back_if_incomplete(project)


def scenes_with_character(project: Project, character_id: uuid.UUID) -> list[Scene]:
    """The scenes whose image shows the character."""
    return [scene for scene in project.scenes if character_id in scene.character_ids]


def lines_of_character(project: Project, character_id: uuid.UUID | None) -> list[DialogueLine]:
    """Every line the character speaks; `None` means the narrator."""
    return [
        line
        for scene in project.scenes
        for line in scene.lines
        if line.character_id == character_id
    ]


def _check_not_generating(assets: Sequence[Asset], what: str) -> None:
    generating = [asset for asset in assets if asset.status is ContentStatus.generating]
    if generating:
        raise InvalidTransitionError(
            f"Some {what} is being generated; wait until it finishes.",
            details={"asset_ids": [str(asset.id) for asset in generating]},
        )


def _script_back_to_review(scene: Scene, reason: InvalidationReason) -> list[Invalidation]:
    if scene.script_status is not ContentStatus.approved:
        return []
    check_content_transition(
        scene.script_status, ContentStatus.pending_approval, is_scene_script=True
    )
    scene.script_status = ContentStatus.pending_approval
    return [Invalidation("scene_script", str(scene.id), reason)]


def _invalidate_scene_images(
    project: Project, scenes: Iterable[Scene], reason: InvalidationReason
) -> list[Invalidation]:
    invalidations: list[Invalidation] = []
    for scene in scenes:
        image = scene.current_image
        if image is not None and image.status in _INVALIDATABLE_STATUSES:
            invalidations.append(Invalidation("image", str(image.id), reason))
            invalidations += set_asset_status(project, image, ContentStatus.draft)
    return invalidations


def check_scenes_can_change(project: Project) -> None:
    """Raise if scenes may not be edited, added, deleted, or reordered right now.

    A completed episode is frozen until it is reopened. A render in progress would
    otherwise finish with stale content and could be approved.
    """
    if project.is_cartoon and project.stage is ProjectStage.completed:
        raise InvalidTransitionError(
            "The episode is completed; reopen it to change it.",
            details={"project_id": str(project.id)},
        )
    render = project.current_render
    if render is not None and render.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The video is being rendered; wait until it finishes to change scenes.",
            details={"project_id": str(project.id), "render_id": str(render.id)},
        )


def apply_scenes_changed(project: Project) -> list[Invalidation]:
    """Call after adding, deleting, or reordering scenes.

    Call check_scenes_can_change() before mutating; this re-checks as a safety net, and the
    caller must roll back its transaction if it raises.
    """
    check_scenes_can_change(project)
    return _invalidate_current_render(
        project, InvalidationReason.scenes_changed
    ) + _move_stage_back_if_incomplete(project)


def _invalidate_current_render(project: Project, reason: InvalidationReason) -> list[Invalidation]:
    render = project.current_render
    if render is None or render.status not in _INVALIDATABLE_STATUSES:
        return []
    check_content_transition(render.status, ContentStatus.draft)
    render.status = ContentStatus.draft
    return [Invalidation("render", str(render.id), reason)]


# --- Compilations ----------------------------------------------------------------------


def check_compilation_can_change(compilation: Compilation) -> None:
    """Raise while the compilation's render is generating: it would finish from stale
    episodes (or order, or title cards) and could be approved."""
    render = compilation.current_render
    if render is not None and render.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "The compilation is being rendered; wait until it finishes.",
            details={"compilation_id": str(compilation.id), "render_id": str(render.id)},
        )


def invalidate_compilation_render(
    compilation: Compilation, reason: InvalidationReason
) -> list[Invalidation]:
    """The compilation's current render goes to draft (approved / pending_approval only).
    409 while it is generating."""
    check_compilation_can_change(compilation)
    render = compilation.current_render
    if render is None or render.status not in _INVALIDATABLE_STATUSES:
        return []
    set_asset_status(compilation, render, ContentStatus.draft)
    return [Invalidation("compilation_render", str(render.id), reason)]


# --- Stage gates ------------------------------------------------------------------------


def stage_order(project: Project) -> tuple[ProjectStage, ...]:
    """The project's stages in order (the same for both formats)."""
    return STAGE_ORDER


def stage_index(project: Project, stage: ProjectStage) -> int:
    return stage_order(project).index(stage)


def _is_stage_complete(project: Project, stage: ProjectStage) -> bool:
    scenes = project.scenes
    match stage:
        case ProjectStage.script:
            return bool(scenes) and all(
                scene.script_status is ContentStatus.approved
                and (not project.is_cartoon or bool(scene.lines))
                for scene in scenes
            )
        case ProjectStage.storyboard:
            return bool(scenes) and all(_is_approved(scene.current_image) for scene in scenes)
        case ProjectStage.voiceover:
            if project.is_cartoon:
                return bool(scenes) and all(
                    bool(scene.lines)
                    and all(_is_approved(line.current_audio) for line in scene.lines)
                    for scene in scenes
                )
            return bool(scenes) and all(_is_approved(scene.current_audio) for scene in scenes)
        case ProjectStage.animation:
            return bool(scenes) and all(_is_clip_ready(project, scene) for scene in scenes)
        case ProjectStage.render:
            return _is_approved(project.current_render)
        case ProjectStage.completed:
            return False  # No gate after completed, so the search always stops here.


def _is_clip_ready(project: Project, scene: Scene) -> bool:
    """An approved clip made from the scene's current image (the audio duration is kept in
    step by `apply_audio_duration_change`)."""
    clip, image = scene.current_clip, scene.current_image
    if not _is_approved(clip) or image is None or clip is None:
        return False
    if is_audio_driven(clip) and not is_driven_by_current_speech(project, scene, clip):
        return False
    return any(
        item.get("type") == "scene_image" and item.get("id") == str(image.id)
        for item in clip.reference_snapshot
    )


def _is_approved(asset: Asset | None) -> bool:
    return asset is not None and asset.status is ContentStatus.approved


def earliest_incomplete_stage(project: Project) -> ProjectStage:
    """The first stage whose gate is not met, or `completed` when every gate is met."""
    return next(stage for stage in stage_order(project) if not _is_stage_complete(project, stage))


def advance_stage(project: Project) -> ProjectStage:
    """Move the project one stage forward (the "Continue" button). 409 if the gate is not met."""
    if project.stage is ProjectStage.completed:
        raise InvalidTransitionError("The project is already completed.")

    order = stage_order(project)
    current_index = order.index(project.stage)
    if order.index(earliest_incomplete_stage(project)) <= current_index:
        raise InvalidTransitionError(
            f"Cannot leave stage '{project.stage}': not every item is approved.",
            details={"stage": project.stage.value},
        )
    project.stage = order[current_index + 1]
    return project.stage


def check_stage_reached(project: Project, stage: ProjectStage) -> None:
    """Raise unless the project is at `stage` or later (work for a stage needs its gate passed)."""
    if stage_index(project, project.stage) < stage_index(project, stage):
        raise InvalidTransitionError(
            f"The project must reach the '{stage}' stage first; it is at '{project.stage}'.",
            details={"stage": project.stage.value, "required_stage": stage.value},
        )


def _move_stage_back_if_incomplete(project: Project) -> list[Invalidation]:
    order = stage_order(project)
    earliest = earliest_incomplete_stage(project)
    if order.index(earliest) >= order.index(project.stage):
        return []
    project.stage = earliest
    return [Invalidation("project_stage", str(project.id), InvalidationReason.upstream_incomplete)]


# M42: a subscription's states. Paddle is the truth; an event asking for a transition this
# table refuses is stored and not applied (`billing_events.error_message`).
SUBSCRIPTION_TRANSITIONS: dict[SubscriptionStatus, frozenset[SubscriptionStatus]] = {
    SubscriptionStatus.trialing: frozenset(
        {SubscriptionStatus.active, SubscriptionStatus.past_due, SubscriptionStatus.canceled}
    ),
    SubscriptionStatus.active: frozenset(
        {SubscriptionStatus.past_due, SubscriptionStatus.paused, SubscriptionStatus.canceled}
    ),
    SubscriptionStatus.past_due: frozenset(
        {SubscriptionStatus.active, SubscriptionStatus.canceled, SubscriptionStatus.paused}
    ),
    SubscriptionStatus.paused: frozenset({SubscriptionStatus.active, SubscriptionStatus.canceled}),
    SubscriptionStatus.canceled: frozenset(),
}


def set_subscription_status(subscription: Subscription, target: SubscriptionStatus) -> None:
    """Move a subscription along (the same state again is no change)."""
    if subscription.status is target:
        return
    if target not in SUBSCRIPTION_TRANSITIONS[subscription.status]:
        raise InvalidTransitionError(
            f"Cannot change subscription status from '{subscription.status}' to '{target}'.",
            details={"from": subscription.status.value, "to": target.value},
        )
    subscription.status = target


# M50: an email. `sending` marks a row a worker took (no row lock is held during the HTTP
# call); a worker that died mid-send leaves it `sending`, put back to `queued` later (the
# provider's idempotency key makes a second call answer the first one).
EMAIL_TRANSITIONS: dict[EmailStatus, frozenset[EmailStatus]] = {
    EmailStatus.queued: frozenset(
        {EmailStatus.sending, EmailStatus.skipped, EmailStatus.suppressed}
    ),
    EmailStatus.sending: frozenset(
        {
            EmailStatus.sent,
            EmailStatus.failed,
            EmailStatus.queued,
            EmailStatus.skipped,
            EmailStatus.suppressed,
        }
    ),
    EmailStatus.sent: frozenset(),
    EmailStatus.failed: frozenset(),
    EmailStatus.skipped: frozenset(),
    EmailStatus.suppressed: frozenset(),
}


def set_email_status(message: EmailMessage, target: EmailStatus) -> None:
    """Move an email along (CLAUDE.md §5 "Emails"); 409 for anything else."""
    if target not in EMAIL_TRANSITIONS[message.status]:
        raise InvalidTransitionError(
            f"Cannot change email status from '{message.status}' to '{target}'.",
            details={"from": message.status.value, "to": target.value},
        )
    message.status = target
