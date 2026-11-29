import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.enums import (
    MAX_AUDIO_TAGS,
    AmbientMode,
    AudioTag,
    ClipSource,
    ContentStatus,
    EndFrameMode,
    SceneShot,
)
from app.db.models.dialogue_line import DialogueLine
from app.db.models.scene import Scene
from app.providers.base import (
    MAX_CAST_PER_EPISODE,
    MAX_END_STATE_LENGTH,
    MAX_MOTION_PROMPT_LENGTH,
    MAX_RECURRING_SUBJECTS,
)
from app.schemas.asset import AudioAssetRead, ImageAssetRead, LineAudioAssetRead, VideoClipAssetRead
from app.schemas.regenerate import RegenerateReasonBody
from app.services.state_machine import InvalidatedItemType, Invalidation, InvalidationReason

SceneText = Annotated[str, Field(min_length=1, max_length=5000)]
LineText = Annotated[str, Field(min_length=1, max_length=1000)]
LineStyle = Annotated[
    str, Field(max_length=200, description="Emotion / delivery for this line, e.g. 'excited'.")
]
AudioTags = Annotated[
    list[AudioTag],
    Field(
        max_length=MAX_AUDIO_TAGS,
        description="M28: 0-2 ElevenLabs audio tags spoken before the line (ElevenLabs "
        "series only; Gemini ignores them).",
    ),
]
CharacterIds = Annotated[
    list[uuid.UUID],
    Field(
        max_length=MAX_CAST_PER_EPISODE,
        description="Episodes only: cast members in the image, in reference-image order.",
    ),
]


class DialogueLineRead(BaseModel):
    id: uuid.UUID
    scene_id: uuid.UUID
    position: int
    character_id: uuid.UUID | None = Field(description="null: the narrator.")
    text: str
    style: str
    audio_tags: list[AudioTag]
    current_audio: LineAudioAssetRead | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, line: DialogueLine) -> "DialogueLineRead":
        audio = line.current_audio
        return cls(
            id=line.id,
            scene_id=line.scene_id,
            position=line.position,
            character_id=line.character_id,
            text=line.text,
            style=line.style,
            audio_tags=[AudioTag(tag) for tag in line.audio_tags if tag in AudioTag.__members__],
            current_audio=LineAudioAssetRead.from_model(audio) if audio is not None else None,
            created_at=line.created_at,
            updated_at=line.updated_at,
        )


class SceneRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    position: int
    narration: str
    image_prompt: str
    script_status: ContentStatus
    motion_prompt: str = Field(description="English: what moves in the clip; '' until written.")
    ambient_mode: AmbientMode | None = Field(
        description="Keep or drop the clip's own sound; null: the project's default."
    )
    clip_source: ClipSource = Field(
        description="How the next clip is made: `ai` (the video model) or `camera` (a free "
        "camera move over the still)."
    )
    shot: SceneShot | None = Field(
        default=None,
        description="M32, episodes: the script writer's framing; null for narration and "
        "scenes added by hand.",
    )
    has_dialogue_on_screen: bool | None = Field(
        default=None,
        description="M32, episodes: a speaking character is seen speaking (lip-sync).",
    )
    has_background_crowd: bool = Field(
        default=False,
        description="Release 1.9: the image may show a crowd far behind the main subjects "
        "(a stadium); false keeps everyone else out of the picture.",
    )
    current_image: ImageAssetRead | None
    current_audio: AudioAssetRead | None = Field(description="Narration only.")
    current_clip: VideoClipAssetRead | None
    lines: list[DialogueLineRead] = Field(description="Episodes only: the dialogue, in order.")
    location_id: uuid.UUID | None = Field(
        default=None, description="Episodes: the series location the scene is set in."
    )
    character_ids: list[uuid.UUID] = Field(
        description="Episodes only: the characters in the image, in reference-image order."
    )
    subject_ids: list[uuid.UUID] = Field(
        description="M33, narration only: the project's recurring subjects its image shows."
    )
    end_frame: EndFrameMode = Field(
        default=EndFrameMode.off,
        description="M33: `on`: the AI clip ends on `current_end_frame`.",
    )
    end_state: str = Field(
        default="", description="M33, English: the last frame of the shot ('' until written)."
    )
    current_end_frame: ImageAssetRead | None = Field(
        default=None,
        description="M33: the end-frame image, an edit of the approved image showing `end_state`.",
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, scene: Scene) -> "SceneRead":
        image, audio = scene.current_image, scene.current_audio
        return cls(
            lines=[DialogueLineRead.from_model(line) for line in scene.lines],
            character_ids=scene.character_ids,
            subject_ids=[uuid.UUID(subject_id) for subject_id in scene.subject_ids],
            location_id=scene.location_id,
            id=scene.id,
            project_id=scene.project_id,
            position=scene.position,
            narration=scene.narration,
            image_prompt=scene.image_prompt,
            script_status=scene.script_status,
            motion_prompt=scene.motion_prompt,
            ambient_mode=scene.ambient_mode,
            clip_source=scene.clip_source,
            shot=scene.shot,
            has_dialogue_on_screen=scene.has_dialogue_on_screen,
            has_background_crowd=scene.has_background_crowd,
            current_clip=(
                VideoClipAssetRead.from_model(scene.current_clip)
                if scene.current_clip is not None
                else None
            ),
            current_image=ImageAssetRead.from_model(image) if image is not None else None,
            current_audio=AudioAssetRead.from_model(audio) if audio is not None else None,
            end_frame=scene.end_frame,
            end_state=scene.end_state,
            current_end_frame=(
                ImageAssetRead.from_model(scene.current_end_frame)
                if scene.current_end_frame is not None
                else None
            ),
            created_at=scene.created_at,
            updated_at=scene.updated_at,
        )


class SceneCreate(BaseModel):
    narration: SceneText | None = Field(
        default=None, description="Required for narration projects; not allowed for episodes."
    )
    image_prompt: SceneText
    position: int | None = Field(default=None, ge=0, description="0-based; default: last.")
    character_ids: CharacterIds | None = None


MotionPrompt = Annotated[str, Field(max_length=MAX_MOTION_PROMPT_LENGTH)]
EndState = Annotated[str, Field(max_length=MAX_END_STATE_LENGTH)]


class CharacterRegionEdit(BaseModel):
    """One character's box on a scene image (M26)."""

    character_id: uuid.UUID
    box: list[int] | None = Field(
        description="[ymin, xmin, ymax, xmax], each 0-1000; null: not visible.",
        min_length=4,
        max_length=4,
    )


class CharacterRegionsUpdate(BaseModel):
    regions: list[CharacterRegionEdit] = Field(min_length=1, max_length=6)


class SceneUpdate(BaseModel):
    narration: SceneText | None = None
    image_prompt: SceneText | None = None
    position: int | None = Field(default=None, ge=0)
    character_ids: CharacterIds | None = None
    motion_prompt: MotionPrompt | None = Field(
        default=None, description="English: what moves in the scene's clip (Animation stage)."
    )
    ambient_mode: AmbientMode | None = Field(
        default=None,
        description="Keep or drop the clip's own sound; an explicit null follows the default.",
    )
    clip_source: ClipSource | None = Field(
        default=None,
        description="Budget mode: `camera` makes the next clip a free camera move over the "
        "still, `ai` a video-model clip. Invalidates nothing.",
    )
    location_id: uuid.UUID | None = Field(
        default=None,
        description="Episodes: the series location the scene is set in; an explicit null "
        "sets it in none. Changing it sends the image back to draft.",
    )
    subject_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=MAX_RECURRING_SUBJECTS,
        description="M33, narration only: the recurring subjects its image shows. A change "
        "sends the image back to draft.",
    )
    end_frame: EndFrameMode | None = Field(
        default=None,
        description="M33: `on` makes the next AI clip end on the end frame; a switch sends "
        "an AI clip back to draft.",
    )
    end_state: EndState | None = Field(
        default=None,
        description="M33, English: the last frame of the shot; applies to the next end frame.",
    )
    has_background_crowd: bool | None = Field(
        default=None,
        description="Release 1.9: allow a crowd far behind the main subjects in the image. A "
        "change sends the image back to draft.",
    )


class LineCreate(BaseModel):
    character_id: uuid.UUID | None = Field(
        default=None, description="A cast member; null: the narrator."
    )
    text: LineText
    style: LineStyle = ""
    audio_tags: AudioTags = []
    position: int | None = Field(default=None, ge=0, description="0-based; default: last.")


class LineUpdate(BaseModel):
    """Only the fields sent are changed; `character_id: null` makes it a narrator line."""

    character_id: uuid.UUID | None = None
    text: LineText | None = None
    style: LineStyle | None = None
    audio_tags: AudioTags | None = None
    position: int | None = Field(default=None, ge=0)


class InvalidationRead(BaseModel):
    """One item that became stale because of the change, and why."""

    item_type: InvalidatedItemType
    item_id: uuid.UUID
    reason: InvalidationReason
    project_id: uuid.UUID | None = Field(
        description="The episode the item belongs to (series-level changes); null otherwise."
    )
    details: dict[str, str] | None = Field(description="Extra facts about the item, or null.")

    @classmethod
    def from_invalidation(cls, invalidation: Invalidation) -> "InvalidationRead":
        return cls(
            item_type=invalidation.item_type,
            item_id=uuid.UUID(invalidation.item_id),
            reason=invalidation.reason,
            project_id=uuid.UUID(invalidation.project_id) if invalidation.project_id else None,
            details=invalidation.details,
        )


def invalidation_reads(invalidations: list[Invalidation]) -> list[InvalidationRead]:
    return [InvalidationRead.from_invalidation(item) for item in invalidations]


class SceneChangeRead(BaseModel):
    scene: SceneRead
    invalidations: list[InvalidationRead]


class ImageRegenerate(BaseModel):
    instruction: str | None = Field(
        default=None,
        min_length=1,
        max_length=500,
        description="Edit the current image instead of drawing a new one: what to change "
        "(e.g. 'make the sky stormy'); the rest of the image is kept.",
    )
    reason: RegenerateReasonBody | None = Field(
        default=None, description="M33: why; adds a correction line to the prompt."
    )
    source_scene_id: uuid.UUID | None = Field(
        default=None,
        description="M36: start from an earlier scene's approved image (needs an "
        "`instruction`: what changes).",
    )


class SceneRewrite(BaseModel):
    instruction: str = Field(
        min_length=1,
        max_length=500,
        description="How to rewrite the scene, e.g. 'shorter' or 'funnier, for children'.",
    )


class SceneSplit(BaseModel):
    at: int = Field(
        ge=0,
        description="Narration: the character offset where the second part begins. "
        "Episodes: the index of the first line that moves to the new scene.",
    )


class SceneSplitRead(BaseModel):
    scene: SceneRead
    new_scene: SceneRead
    invalidations: list[InvalidationRead]


class LineChangeRead(BaseModel):
    line: DialogueLineRead
    invalidations: list[InvalidationRead]
