import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.db.enums import (
    AmbienceProviderName,
    ClipSource,
    CostKind,
    VideoProviderName,
    VideoResolution,
)
from app.schemas.job import JobRead
from app.schemas.regenerate import RegenerateReasonBody
from app.schemas.scene import InvalidationRead, SceneRead

Money = float


class ClipSourceOptionRead(BaseModel):
    """One clip source of a scene (M25): who would make it, its cost, and why not."""

    source: ClipSource
    provider: VideoProviderName | None = Field(description="Null: no such engine here.")
    cost_usd: Money | None = Field(description="Null when it cannot be planned.")
    problem: str | None = Field(
        description="Why it cannot be used: engine_not_allowed, engine_not_configured, "
        "no_character_shown, too_many_characters, no_speaker_shown, regions_missing (M26), "
        "audio_not_approved, "
        "no_audio, or scene_too_long."
    )


class SceneClipEstimateRead(BaseModel):
    scene_id: uuid.UUID
    provider: VideoProviderName | None = Field(
        description="Who makes the clip with the scene's clip source (M25)."
    )
    sources: list[ClipSourceOptionRead] = Field(
        description="AI, lip-sync, and camera, each with its cost or problem (M25)."
    )
    needed_ms: int | None = Field(description="The scene length: audio + padding.")
    segment_seconds: list[int] = Field(description="The planned segments; empty without a plan.")
    slowdown: float = Field(description="1.0: trimmed; above 1: slowed down to fit.")
    cost_usd: Money
    problem: str | None = Field(
        description="Why the scene cannot be planned: `no_audio` or `scene_too_long`."
    )
    ambience_cost_usd: Money | None = Field(
        default=None,
        description="M31: the sound generated after the clip by itself (null: none follows).",
    )
    end_frame_cost_usd: Money | None = Field(
        default=None,
        description="M33: what one end-frame image costs (null: the scene's end frame is off).",
    )


class ClipEstimateRead(BaseModel):
    """What the clips would cost before anything is queued. `total_usd` is what
    `expected_cost_usd` must be when generating them."""

    provider: VideoProviderName = Field(description="The AI clip engine of this server.")
    resolution: VideoResolution
    price_per_second_usd: Money = Field(
        description="The AI engine's estimated price of a second of clip (0: free)."
    )
    scenes: list[SceneClipEstimateRead]
    total_usd: Money
    ambience_total_usd: Money = Field(
        default=0,
        description="M31: the sounds that follow the clips by themselves (not in `total_usd`; "
        "queued after each clip, skipped past the budget).",
    )


class ClipsGenerateRequest(BaseModel):
    include_existing: bool = Field(
        default=False, description="Every scene gets a new clip (the full price again)."
    )
    expected_cost_usd: Money = Field(
        ge=0, description="The estimate the user saw; 409 `cost_changed` if it differs now."
    )


class ClipRegenerateRequest(BaseModel):
    expected_cost_usd: Money = Field(ge=0, description="The estimate the user saw.")
    reason: RegenerateReasonBody | None = Field(
        default=None, description="M33: why; adds a correction line to the prompt."
    )


# A bound on the list, above any real project's scene count.
MAX_SCENES_FOR_PROMPTS = 200


class MotionPromptsGenerateRequest(BaseModel):
    include_existing: bool = Field(
        default=False, description="Rewrite prompts that already exist, too."
    )
    scene_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=MAX_SCENES_FOR_PROMPTS,
        description="Only these scenes; their prompts are rewritten even when they exist.",
    )
    fix_issues: bool = Field(
        default=False,
        description="M33: with `scene_ids`, the writer gets what the check of each scene's "
        "current clip found, to avoid it (409 when none of them has an issue).",
    )


class SceneClipChangeRead(BaseModel):
    scene: SceneRead
    invalidations: list[InvalidationRead]


class SpendingRead(BaseModel):
    """What was spent on paid generations. For a series: everything of the series (its
    characters, voices, and episodes); `reserved_usd` is the estimate of its queued and
    running paid jobs."""

    spent_usd: Money
    reserved_usd: Money | None = Field(description="Series only.")
    limit_usd: Money | None = Field(description="Series only; null: no limit.")
    remaining_usd: Money | None = Field(description="Series with a limit only.")
    unknown_price_kinds: list[CostKind] = Field(
        default_factory=list,
        description="Kinds of recorded calls whose price is unknown and not in `spent_usd` "
        "(Voice Design has no published price).",
    )


class AudioMixRead(BaseModel):
    """How a clip's ambience is mixed under the speech (render and preview alike)."""

    ambient_level_db: float = Field(description="The ambience's level (dB).")
    ambient_duck_db: float = Field(description="How much more it is lowered while speaking (dB).")
    ambient_duck_ramp_ms: int = Field(description="The ramp before and after each speech (ms).")


class VideoEngineRead(BaseModel):
    """One way clips are made: the server's AI clip engine (M27: Wan 2.2 or the free
    placeholder), or the lip-sync talking head (M25)."""

    provider: VideoProviderName
    model: str
    basis: Literal["compute", "free"] = Field(
        description="compute: estimated from the GPU time (RunPod), recorded from the time "
        "it ran; free: costs nothing (the placeholder)."
    )
    price_per_second_usd: Money = Field(
        description="The estimated price of one second of clip (0 when free)."
    )
    max_segment_seconds: int = Field(description="The longest segment it makes at once.")
    is_platform: bool = Field(description="Paid by the platform, not the user's key.")
    is_allowed: bool = Field(description="Whether the user's role may use it.")
    unavailable_reason: str | None = Field(description="Why this server cannot call it.")


class SoundEngineRead(BaseModel):
    """M31: who makes a clip's sound (MMAudio on RunPod from the finished clip, M31b
    ElevenLabs Sound Effects from the scene's sound description, or the free placeholder)."""

    provider: AmbienceProviderName
    model: str
    basis: Literal["compute", "per_second", "free"] = Field(
        description="`compute`: GPU time (estimated); `per_second`: a price per second of "
        "sound (ElevenLabs, at most one 30 s generation per clip); `free`."
    )
    price_per_second_usd: Money = Field(description="Per second of clip (0 when free).")
    is_commercial_use_allowed: bool = Field(
        description="M31b: false for MMAudio, whose weights are licensed for non-commercial "
        "use only."
    )
    is_platform: bool
    is_allowed: bool
    unavailable_reason: str | None
    is_automatic: bool = Field(
        description="A sound follows every RunPod clip of a scene that keeps its ambience."
    )


class QualityPriceRead(BaseModel):
    """M33 Q7: what quality mode may add to a typical scene at most (the series and project
    forms show it in one line)."""

    scene_usd: Money = Field(description="A typical scene: image, speech, AI clip, checks.")
    extra_usd: Money = Field(
        description="Every image fixed once, every voice redone once, every clip repaired "
        "once (M37)."
    )
    extra_with_candidates_usd: Money = Field(description="And every image drawn twice.")
    extra_percent: int
    extra_with_candidates_percent: int
    is_free: bool = Field(description="Nothing quality mode adds is paid (test engines).")


class VideoPricingRead(BaseModel):
    """How this server makes clips and what a second of clip costs, shown next to the
    video settings and on the Animation page (M27: one AI engine, no tiers)."""

    ai: VideoEngineRead = Field(description="The AI clip engine (`clip_source = ai`).")
    lip_sync: VideoEngineRead | None = Field(description="Null: no talking head here.")
    ambience: SoundEngineRead | None = Field(
        default=None, description="M31: the clip sound engine; null: this server makes none."
    )
    quality: QualityPriceRead | None = Field(
        default=None, description="M33: what quality mode may add to a typical scene."
    )


class ClipSoundRead(BaseModel):
    """M31: "Generate sound" for one clip version: its price, why it cannot be made, and
    the clip's latest sound job (running, or why it failed)."""

    provider: AmbienceProviderName | None
    cost_usd: Money
    can_generate: bool
    problem: str | None = Field(
        description="engine_not_configured, engine_not_allowed, not_finished, generating, "
        "too_long, no_prompt (M31b: the scene has no sound description), or scenes_locked; "
        "null when it can."
    )
    has_ambience: bool = Field(description="The clip already has a sound (kept or made).")
    latest_job: JobRead | None


class ClipSoundGenerateRequest(BaseModel):
    expected_cost_usd: Money = Field(ge=0, description="The price of the sound the user saw.")


class ClipContinuationRead(BaseModel):
    """What "Continue" would do for a failed clip: keep its finished (paid) segments and
    generate only the rest."""

    can_continue: bool
    finished_segments: int
    total_segments: int
    remaining_seconds: int
    cost_usd: float = Field(description="The price of the remaining segments.")
    problem: str | None = Field(
        description="Why it cannot: not_failed, nothing_finished, image_changed, or "
        "provider_changed; null when it can."
    )


class ClipContinueRequest(BaseModel):
    expected_cost_usd: float = Field(
        ge=0, description="The cost of the remaining segments the user saw."
    )


class ClipEtaRead(BaseModel):
    """M36: one clip being made and how long it should still take (an estimate)."""

    scene_id: uuid.UUID
    clip_id: uuid.UUID
    job_id: uuid.UUID
    provider: VideoProviderName
    state: Literal["waiting_for_slot", "in_queue", "running"] = Field(
        description="Waiting for one of our slots, in RunPod's queue, or running."
    )
    elapsed_seconds: int
    remaining_seconds: int = Field(
        description="Estimated GPU time of the segments still to make, less what has run."
    )


class ProjectClipEtaRead(BaseModel):
    """M36: the project's clips being made, in queue order, and when the last should end."""

    clips: list[ClipEtaRead]
    eta_seconds: int | None = Field(description="Seconds from now; null: nothing is running.")


class AutoClipsRequest(BaseModel):
    """M36, narration: start each scene's clip as soon as its image and speech are
    approved."""

    is_enabled: bool
    expected_cost_usd: Money | None = Field(
        default=None,
        ge=0,
        description="Switching on: the estimate of every scene still lacking a clip, as the "
        "user saw it (409 `cost_changed` if it differs); the most automatic clips may spend.",
    )


class SceneEstimatesRead(BaseModel):
    """M36: what regenerating each paid asset of a scene costs (0: a free engine)."""

    scene_id: uuid.UUID
    image_usd: Money = Field(description="One image (two with quality mode's candidates).")
    end_frame_usd: Money | None = Field(description="Null while the end frame is off.")
    speech_usd: Money = Field(description="The scene's speech (episode: every line's).")
    line_usd: dict[str, Money] = Field(description="Episodes: each line's speech, by line id.")


class ProjectEstimatesRead(BaseModel):
    """M36: the price of each paid button, and what each stage still costs ("To finish")."""

    scenes: list[SceneEstimatesRead]
    storyboard_usd: Money = Field(description="Images still missing (none, draft, failed).")
    voiceover_usd: Money = Field(description="Speech still missing.")
    animation_usd: Money = Field(description="Clips still missing (as the clip estimate).")
    total_usd: Money


class SeriesEstimatesRead(BaseModel):
    """M36: the price of one character design view (0: a free engine)."""

    design_view_usd: Money
