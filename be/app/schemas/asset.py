import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.enums import (
    CharacterView,
    ContentStatus,
    MusicRole,
    VideoProviderName,
    VideoResolution,
)
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.providers.base import ClipIssueCode
from app.services.media_service import media_url, review_frame_url


class _AssetRead(BaseModel):
    id: uuid.UUID
    version: int
    is_current: bool
    status: ContentStatus
    error_message: str | None
    file_url: str | None = Field(
        description="Relative to the API base URL; includes the version (`?v=`)."
    )
    created_at: datetime
    updated_at: datetime


class CharacterRegionRead(BaseModel):
    """Where a character shown in an episode scene is on the image (M26)."""

    character_id: uuid.UUID
    # [ymin, xmin, ymax, xmax], 0-1000; null: not visible.
    box: list[int] | None
    source: Literal["detected", "edited"]


ImageIssueCode = Literal[
    "character_count",
    "faces_hidden",
    "text_in_image",
    "style_mismatch",
    "anatomy",
    "physics",
    "identity",
    "composition",
    "missing_prop",
    "open_edge",
    "other",
]
IssueSeverity = Literal["minor", "major"]


class ImageIssueRead(BaseModel):
    """Something the image check found (M32): a code and the model's English sentence;
    M33: its severity (checks made before it read as minor)."""

    code: ImageIssueCode
    detail: str
    severity: IssueSeverity = "minor"


class CandidateRead(BaseModel):
    """M33: this version was one of two candidates drawn together."""

    score: int = Field(description="A major issue counts 3, a minor 1; lower is better.")
    is_chosen: bool


class ImageReviewRead(BaseModel):
    """What the image check found on a generated image version (M32), and what quality mode
    did with it (M33)."""

    issues: list[ImageIssueRead]
    is_auto_fix: bool = Field(
        default=False, description="M33: this version is an automatic fix of an earlier one."
    )
    auto_fix_job_id: uuid.UUID | None = Field(
        default=None, description="M33: the automatic fix queued from this version."
    )
    auto_fix_skipped: Literal["budget", "blocked"] | None = Field(
        default=None, description="M33: why no automatic fix was queued for a major issue."
    )
    candidate: CandidateRead | None = None

    @classmethod
    def from_stored(cls, review: dict[str, Any]) -> "ImageReviewRead":
        return cls.model_validate(
            {
                "issues": review.get("issues", []),
                "is_auto_fix": bool(review.get("is_auto_fix")),
                "auto_fix_job_id": review.get("auto_fix_job_id"),
                "auto_fix_skipped": review.get("auto_fix_skipped"),
                "candidate": review.get("candidate"),
            }
        )


class ImageAssetRead(_AssetRead):
    scene_id: uuid.UUID
    prompt_snapshot: str | None
    # Null until detected (M26; only episode scenes that lip-sync several characters).
    character_regions: list[CharacterRegionRead] | None = None
    review: ImageReviewRead | None = Field(
        default=None,
        description="M32: what the image check found; null until checked (and for uploads).",
    )

    @classmethod
    def from_model(cls, image: ImageAsset) -> "ImageAssetRead":
        return cls(
            id=image.id,
            scene_id=image.scene_id,
            version=image.version,
            is_current=image.is_current,
            status=image.status,
            prompt_snapshot=image.prompt_snapshot,
            character_regions=(
                [CharacterRegionRead.model_validate(entry) for entry in image.character_regions]
                if image.character_regions is not None
                else None
            ),
            review=(
                ImageReviewRead.from_stored(image.review)
                # Checked: the check stored its job (M33 may record a fix before that).
                if image.review is not None and "job_id" in image.review
                else None
            ),
            error_message=image.error_message,
            file_url=media_url("images", image),
            created_at=image.created_at,
            updated_at=image.updated_at,
        )


class ImageAssetList(BaseModel):
    """Every version of a scene's image, newest first."""

    images: list[ImageAssetRead]


class PitchCheckRead(BaseModel):
    """M33: the speech's median pitch against the project's other approved speech of the
    same voice (no reference yet: `reference_hz` null)."""

    median_hz: float | None
    reference_hz: float | None
    difference_percent: float | None
    is_flagged: bool


class MisreadWordRead(BaseModel):
    expected: str
    heard: str


class SpeechCheckRead(BaseModel):
    """M33: what a transcript of the speech found against its text."""

    skipped: list[str]
    extra: list[str]
    misread: list[MisreadWordRead]
    misheard_names: list[MisreadWordRead] = Field(
        default_factory=list,
        description="M37: names heard as another word; not counted (the check mishears names).",
    )
    is_cut_off: bool
    is_flagged: bool


class TakeRead(BaseModel):
    """M33: this version was compared with an automatic redo (or is one)."""

    score: float = Field(description="Pitch difference in threshold units + differing words.")
    is_chosen: bool


class AudioReviewRead(BaseModel):
    """M33: what the checks of a generated speech file found, and what quality mode did."""

    pitch: PitchCheckRead | None = None
    speech: SpeechCheckRead | None = None
    is_speech_pending: bool = Field(
        default=False, description="The transcript check is queued or running."
    )
    is_redo: bool = Field(default=False, description="An automatic redo of an earlier take.")
    redo_job_id: uuid.UUID | None = None
    redo_skipped: Literal["budget", "blocked"] | None = None
    take: TakeRead | None = None

    @classmethod
    def from_stored(cls, review: dict[str, Any] | None) -> "AudioReviewRead | None":
        if not review or "pitch" not in review:
            return None
        return cls.model_validate(
            {
                "pitch": review.get("pitch"),
                "speech": review.get("speech"),
                "is_speech_pending": "speech_job_id" in review and "speech" not in review,
                "is_redo": "redo_of" in review,
                "redo_job_id": review.get("redo_job_id"),
                "redo_skipped": review.get("redo_skipped"),
                "take": review.get("take"),
            }
        )


class AudioAssetRead(_AssetRead):
    scene_id: uuid.UUID
    prompt_snapshot: str | None
    duration_ms: int | None
    subtitle_url: str | None
    review: AudioReviewRead | None = Field(description="M33: null until checked.")

    @classmethod
    def from_model(cls, audio: AudioAsset) -> "AudioAssetRead":
        return cls(
            id=audio.id,
            scene_id=audio.scene_id,
            version=audio.version,
            is_current=audio.is_current,
            status=audio.status,
            prompt_snapshot=audio.prompt_snapshot,
            duration_ms=audio.duration_ms,
            error_message=audio.error_message,
            file_url=media_url("audio", audio),
            subtitle_url=media_url("audio", audio, kind="subtitle"),
            review=AudioReviewRead.from_stored(audio.review),
            created_at=audio.created_at,
            updated_at=audio.updated_at,
        )


class ClipIssueRead(BaseModel):
    code: ClipIssueCode
    detail: str = Field(description="One English sentence from the check.")
    severity: IssueSeverity
    seconds: float = Field(description="When in the clip it is seen.")
    frame_url: str = Field(description="The frame it is seen in (JPEG).")


class ClipReviewRead(BaseModel):
    """M33: what the check of a generated clip found; it never regenerates the clip."""

    issues: list[ClipIssueRead] = Field(
        description="Major first; empty when the check found nothing."
    )
    cut_ms: int | None = Field(
        default=None, description="M37: where the render cuts the clip; frames stop there."
    )
    intruder_seconds: float | None = Field(
        default=None, description="M37: when someone not in the first frame appears."
    )
    clean_ms: int | None = Field(
        default=None, description="M37: how much of the clip comes before them."
    )
    can_use_clean_part: bool = Field(
        default=False,
        description='M37: the clean part covers the scene ("Use the clean part", free).',
    )
    auto_repair_job_id: uuid.UUID | None = Field(
        default=None, description="M37: quality mode's one automatic repair of this version."
    )
    auto_repair_skipped: Literal["budget", "blocked"] | None = Field(
        default=None, description="M37: why the automatic repair did not run."
    )
    fallback: Literal["camera"] | None = Field(
        default=None,
        description="M37: the repair walked in too: the free camera move is suggested.",
    )

    @classmethod
    def from_clip(cls, clip: VideoClipAsset) -> "ClipReviewRead | None":
        review = clip.review or {}
        if "issues" not in review:
            return None
        return cls(
            cut_ms=review.get("cut_ms"),
            intruder_seconds=review.get("intruder_seconds"),
            clean_ms=review.get("clean_ms"),
            can_use_clean_part=bool(review.get("can_use_clean_part")),
            auto_repair_job_id=review.get("auto_repair_job_id"),
            auto_repair_skipped=review.get("auto_repair_skipped"),
            fallback=review.get("fallback"),
            issues=[
                ClipIssueRead(
                    code=issue["code"],
                    detail=issue["detail"],
                    severity=issue["severity"],
                    seconds=issue["seconds"],
                    frame_url=review_frame_url(clip, int(issue["frame"])),
                )
                for issue in review["issues"]
            ],
        )


class ClipGenerationRead(BaseModel):
    """M37: what the engine was asked to sample with."""

    seed: int | None = Field(description="The first segment's seed; segment k uses seed + k.")
    nag_prompt: str | None = Field(
        description="What negative guidance (NAG) steered away from; null when it was off."
    )

    @classmethod
    def from_clip(cls, clip: VideoClipAsset) -> "ClipGenerationRead | None":
        generation = clip.generation
        if not generation:
            return None
        nag = generation.get("nag") or {}
        seed = generation.get("seed")
        return cls(
            seed=seed if isinstance(seed, int) else None,
            nag_prompt=nag.get("prompt") if isinstance(nag, dict) else None,
        )


class VideoClipAssetRead(_AssetRead):
    """One version of a scene's animated clip (video only)."""

    scene_id: uuid.UUID
    prompt_snapshot: str | None = Field(description="The full video prompt sent.")
    provider: VideoProviderName
    model: str
    resolution: VideoResolution
    segment_seconds: list[int] = Field(description="The plan: seconds of each segment.")
    target_duration_ms: int = Field(description="The scene length the plan covers.")
    estimated_cost_usd: float
    duration_ms: int | None
    image_id: uuid.UUID | None = Field(description="The image the clip starts from.")
    ambience_url: str | None = Field(
        description="The sound generated with the clip (AAC), timed like it; null when none."
    )
    can_restore_ambience: bool = Field(
        description="A finished Veo clip without its ambience (made before M19 kept it): "
        "'Restore ambience' may find it in the downloaded segments (free). Never for other "
        "clips: Wan, lip-sync, and camera clips have no sound of their own, and an upload's "
        "sound is kept when it is imported."
    )
    review: ClipReviewRead | None = Field(
        description="M33: what the check found; null until checked (camera moves and "
        "uploads never are)."
    )
    review_skipped: Literal["budget"] | None = Field(
        default=None, description="M33: not checked, because of the series' spending limit."
    )
    generation: ClipGenerationRead | None = Field(
        default=None,
        description="M37: the seed and negative guidance; null for camera moves, uploads, "
        "and clips made before M37.",
    )

    @classmethod
    def from_model(cls, clip: VideoClipAsset) -> "VideoClipAssetRead":
        image_id = next(
            (item["id"] for item in clip.reference_snapshot if item.get("type") == "scene_image"),
            None,
        )
        return cls(
            id=clip.id,
            scene_id=clip.scene_id,
            version=clip.version,
            is_current=clip.is_current,
            status=clip.status,
            prompt_snapshot=clip.prompt_snapshot,
            provider=clip.provider,
            model=clip.model,
            resolution=clip.resolution,
            segment_seconds=list(clip.segment_seconds),
            target_duration_ms=clip.target_duration_ms,
            estimated_cost_usd=float(clip.estimated_cost_usd),
            duration_ms=clip.duration_ms,
            image_id=uuid.UUID(image_id) if image_id else None,
            ambience_url=media_url("clips", clip, kind="ambience"),
            review=ClipReviewRead.from_clip(clip),
            review_skipped="budget" if (clip.review or {}).get("skipped") else None,
            generation=ClipGenerationRead.from_clip(clip),
            can_restore_ambience=(
                clip.ambience_path is None
                and clip.provider is VideoProviderName.gemini
                and clip.file_path is not None
            ),
            error_message=clip.error_message,
            file_url=media_url("clips", clip),
            created_at=clip.created_at,
            updated_at=clip.updated_at,
        )


class VideoClipAssetList(BaseModel):
    """Every version of a scene's clip, newest first."""

    clips: list[VideoClipAssetRead]


class RenderMusicRead(BaseModel):
    role: MusicRole
    track_id: uuid.UUID


class RenderAssetRead(_AssetRead):
    project_id: uuid.UUID
    duration_ms: int | None
    music: list[RenderMusicRead] = Field(
        description="The music tracks the render plays (episodes), in order."
    )
    subtitle_url: str | None = Field(
        description="The render's merged SRT (burned in or not); null for older renders."
    )
    has_end_card: bool = Field(
        description="M45: the Zoetale end card follows the last scene (the owner's plan when "
        "the render was queued)."
    )

    @classmethod
    def from_model(cls, render: RenderAsset) -> "RenderAssetRead":
        return cls(
            id=render.id,
            project_id=render.project_id,
            version=render.version,
            is_current=render.is_current,
            status=render.status,
            duration_ms=render.duration_ms,
            error_message=render.error_message,
            file_url=media_url("renders", render),
            subtitle_url=media_url("renders", render, kind="subtitle"),
            music=[
                RenderMusicRead(role=MusicRole(item["role"]), track_id=uuid.UUID(item["id"]))
                for item in render.music_snapshot
            ],
            has_end_card=render.has_end_card,
            created_at=render.created_at,
            updated_at=render.updated_at,
        )


class CharacterDesignAssetRead(_AssetRead):
    character_id: uuid.UUID
    view: CharacterView
    prompt_snapshot: str | None

    @classmethod
    def from_model(cls, design: CharacterDesignAsset) -> "CharacterDesignAssetRead":
        return cls(
            id=design.id,
            character_id=design.character_id,
            view=design.view,
            version=design.version,
            is_current=design.is_current,
            status=design.status,
            prompt_snapshot=design.prompt_snapshot,
            error_message=design.error_message,
            file_url=media_url("character-designs", design),
            created_at=design.created_at,
            updated_at=design.updated_at,
        )


class CharacterDesignAssetList(BaseModel):
    """Every version of one design view of a character, newest first."""

    designs: list[CharacterDesignAssetRead]


class LineAudioAssetRead(_AssetRead):
    line_id: uuid.UUID
    prompt_snapshot: str | None
    voice_snapshot: str | None = Field(description="The voice ID this version was spoken with.")
    style_snapshot: str | None
    duration_ms: int | None
    subtitle_url: str | None
    review: AudioReviewRead | None = Field(description="M33: null until checked.")

    @classmethod
    def from_model(cls, audio: LineAudioAsset) -> "LineAudioAssetRead":
        return cls(
            id=audio.id,
            line_id=audio.line_id,
            version=audio.version,
            is_current=audio.is_current,
            status=audio.status,
            prompt_snapshot=audio.prompt_snapshot,
            voice_snapshot=audio.voice_snapshot,
            style_snapshot=audio.style_snapshot,
            duration_ms=audio.duration_ms,
            error_message=audio.error_message,
            file_url=media_url("line-audio", audio),
            subtitle_url=media_url("line-audio", audio, kind="subtitle"),
            review=AudioReviewRead.from_stored(audio.review),
            created_at=audio.created_at,
            updated_at=audio.updated_at,
        )


class LineAudioAssetList(BaseModel):
    """Every audio version of a dialogue line, newest first."""

    audio: list[LineAudioAssetRead]


class AudioAssetList(BaseModel):
    """M36: every audio version of a narration scene, newest first."""

    audio: list[AudioAssetRead]


class RenderAssetList(BaseModel):
    """M36: every render version of a project, newest first."""

    renders: list[RenderAssetRead]
