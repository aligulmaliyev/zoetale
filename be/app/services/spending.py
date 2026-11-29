"""What paid generations cost: the ledger, "Spent", estimates, and the series spending
limit (CLAUDE.md §8 "Spending").

Providers report usage (`providers/usage.py`); the job runner records it here after each
job, whether it succeeded or failed (a billed call counts either way). Before paid work of a
series is queued, `check_budget` compares the series' spending, the estimates of its queued
and running jobs, and the new estimate with its limit.
"""

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import GeminiPriceTable, Settings, ThinkingLevel
from app.db.enums import (
    AmbienceProviderName,
    CostKind,
    JobStatus,
    JobType,
    TtsProviderName,
    VideoProviderName,
)
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import BudgetExceededError
from app.media.ffmpeg import CLIP_PADDING_MS
from app.providers.base import CLIP_REVIEW_FRAMES, MAX_REVIEW_REFERENCES
from app.providers.elevenlabs_tts import character_cost_usd
from app.providers.usage import Usage
from app.services.credits import check_credits, current_pricing
from app.services.video_pricing import VideoPricing

logger = logging.getLogger(__name__)

_PER_MILLION = Decimal(1_000_000)
_CENTS = Decimal("0.0001")
_ACTIVE = (JobStatus.queued, JobStatus.running)
# First key of the per-series budget advisory lock (the second is the series id's hash).
_BUDGET_LOCK_NAMESPACE = 17_172_002
# Estimates: about 4 characters per token; system prompts and thinking add a fixed amount.
_CHARS_PER_TOKEN = 4
_TEXT_OVERHEAD_TOKENS = 1500
# Thinking tokens per call by level (M33). Google publishes no budget per level: these are
# estimates only; the ledger records the real `thought_tokens`.
THINKING_TOKENS: dict[ThinkingLevel, int] = {"low": 1000, "medium": 3000, "high": 6000}
# Gemini TTS: 25 audio tokens per second ($0.00225 per 10 s at $9/1M, pricing page);
# speech runs at about 14 characters per second.
_AUDIO_TOKENS_PER_SECOND = 25
_SPEECH_CHARS_PER_SECOND = 14
# Image output tokens per image size (price per image / $60 per 1M, pricing page).
_IMAGE_TOKENS = {"512": 750, "1K": 1120, "2K": 1680, "4K": 2520}
# Every reference image sent costs about as much input as one generated 1K image.
_REFERENCE_IMAGE_TOKENS = 1120


def _usd(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


def token_cost(usage: Usage, prices: GeminiPriceTable) -> Decimal:
    """A Gemini call's cost from its token counts; an unknown model costs 0 (logged)."""
    model_prices = prices.get(usage.model)
    if model_prices is None:
        logger.warning("No price for Gemini model %s; its cost is recorded as 0", usage.model)
        return Decimal(0)
    units = usage.units
    image_tokens = units.get("output_image_tokens", 0)
    audio_tokens = units.get("output_audio_tokens", 0)
    other_output = max(0, units.get("output_tokens", 0) - image_tokens - audio_tokens)
    output = Decimal(str(model_prices.get("output", 0)))
    text_input_price = Decimal(str(model_prices.get("input", 0)))
    # M33: audio input (the speech check) at its own price when the table has one.
    audio_input = units.get("input_audio_tokens", 0)
    other_input = max(0, units.get("input_tokens", 0) - audio_input)
    total = (
        Decimal(other_input) * text_input_price
        + Decimal(audio_input) * Decimal(str(model_prices.get("input_audio", text_input_price)))
        + Decimal(other_output + units.get("thought_tokens", 0)) * output
        + Decimal(image_tokens) * Decimal(str(model_prices.get("output_image", output)))
        + Decimal(audio_tokens) * Decimal(str(model_prices.get("output_audio", output)))
    )
    return _usd(total / _PER_MILLION)


def request_cost(model: str, prices: GeminiPriceTable) -> Decimal:
    """A call priced per request (Lyria: per clip or song); an unknown model costs 0
    (logged)."""
    price = prices.get(model, {}).get("per_request")
    if price is None:
        logger.warning("No price per request for model %s; its cost is recorded as 0", model)
        return Decimal(0)
    return _usd(Decimal(str(price)))


def usage_cost(usage: Usage, prices: GeminiPriceTable) -> Decimal | None:
    """None: the price is unknown (Voice Design has no published price). Music is priced
    per generation, everything else from its token counts."""
    if usage.cost_usd is not None:
        return usage.cost_usd
    if usage.kind is CostKind.voice_design:
        return None
    if usage.kind is CostKind.music:
        return request_cost(usage.model, prices)
    return token_cost(usage, prices)


async def record_usages(
    session: AsyncSession, job: Job, usages: Sequence[Usage], prices: GeminiPriceTable
) -> list[GenerationCost]:
    """One ledger row per reported usage of `job`; does not commit."""
    if not usages:
        return []
    project_id = job.project_id
    series_id = job.series_id
    if project_id is not None:
        series_id = await session.scalar(select(Project.series_id).where(Project.id == project_id))
    rows = [
        GenerationCost(
            owner_id=job.owner_id,
            series_id=series_id,
            project_id=project_id,
            job_id=job.id,
            kind=usage.kind,
            provider=usage.provider,
            model=usage.model,
            units=dict(usage.units),
            cost_usd=usage_cost(usage, prices),
        )
        for usage in usages
    ]
    session.add_all(rows)
    return rows


async def spent_by_series(session: AsyncSession, series_id: uuid.UUID) -> Decimal:
    """Everything spent for the series: characters, voices, and every episode."""
    total = await session.scalar(
        select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
            GenerationCost.series_id == series_id
        )
    )
    return Decimal(total or 0)


async def unknown_price_kinds(
    session: AsyncSession,
    *,
    series_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
) -> list[CostKind]:
    """The kinds of recorded calls whose price is unknown (not in "Spent"), in a fixed order."""
    owner = (
        GenerationCost.series_id == series_id
        if series_id is not None
        else GenerationCost.project_id == project_id
    )
    kinds = set(
        await session.scalars(
            select(GenerationCost.kind).where(owner, GenerationCost.cost_usd.is_(None)).distinct()
        )
    )
    return [kind for kind in CostKind if kind in kinds]


async def spent_by_project(session: AsyncSession, project_id: uuid.UUID) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(
            GenerationCost.project_id == project_id
        )
    )
    return Decimal(total or 0)


def held_reservation() -> ColumnElement[Decimal]:
    """A queued or running job's reservation still held, as SQL over `Job`: its estimate,
    less what it has already recorded as actually spent (a multi-segment clip records each
    segment when it finishes), never below zero."""
    recorded = (
        select(func.coalesce(func.sum(GenerationCost.cost_usd), 0))
        .where(GenerationCost.job_id == Job.id)
        .correlate(Job)
        .scalar_subquery()
    )
    return func.greatest(func.coalesce(Job.estimated_cost_usd, 0) - recorded, 0)


async def reserved_by_series(session: AsyncSession, series_id: uuid.UUID) -> Decimal:
    """What the series' queued and running paid jobs (its own and its episodes') have
    reserved: the sum of their `held_reservation`. A job that ends releases its
    reservation; its actual costs stay in the ledger."""
    episodes = select(Project.id).where(Project.series_id == series_id)
    total = await session.scalar(
        select(func.coalesce(func.sum(held_reservation()), 0)).where(
            Job.status.in_(_ACTIVE),
            Job.estimated_cost_usd.is_not(None),
            or_(Job.series_id == series_id, Job.project_id.in_(episodes)),
        )
    )
    return Decimal(total or 0)


async def lock_budget(session: AsyncSession, series_id: uuid.UUID) -> None:
    """Serialise "check the limit, then reserve" per series until the transaction ends, so
    parallel requests (e.g. "Generate all clips" on two episodes) cannot both pass the check
    with the same remaining budget. A transaction-level advisory lock: it takes no row lock,
    so it cannot deadlock with the project or series row locks callers already hold."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:series_id))"),
        {"namespace": _BUDGET_LOCK_NAMESPACE, "series_id": str(series_id)},
    )


async def check_budget(
    session: AsyncSession,
    series: Series | None,
    estimate: Decimal,
    *,
    owner_id: uuid.UUID,
    credits: int | None = None,
    exclude_job_ids: Sequence[uuid.UUID] = (),
) -> None:
    """409 `insufficient_credits` when the owner's credits do not cover the work (M42;
    `credits`: the price in credits when it is not just the estimate's), then 409
    `budget_exceeded` when it would take the series past its spending limit. Narration
    projects (no series) and series without a limit have no budget.

    Takes the owner's credit lock and the series' budget lock (held until commit): the
    caller stores the reservation (the jobs' `estimated_cost_usd`) in the same
    transaction, so the next check sees it."""
    pricing = current_pricing()
    await check_credits(
        session,
        owner_id,
        pricing.credits_for(estimate) if credits is None else credits,
        pricing,
        exclude_job_ids=exclude_job_ids,
    )
    if series is None or series.spending_limit_usd is None or estimate <= 0:
        return
    await lock_budget(session, series.id)
    # Read again under the lock: a limit changed meanwhile applies.
    limit = await session.scalar(select(Series.spending_limit_usd).where(Series.id == series.id))
    if limit is None:
        return
    spent = await spent_by_series(session, series.id)
    reserved = await reserved_by_series(session, series.id)
    remaining = _usd(Decimal(limit) - spent - reserved)
    if estimate > remaining:
        raise BudgetExceededError(
            f"This would cost about ${estimate:.2f}, but only ${max(remaining, Decimal(0)):.2f} "
            f"of the series' ${Decimal(limit):.2f} limit is left.",
            details={
                "remaining_usd": float(max(remaining, Decimal(0))),
                "estimate_usd": float(estimate),
                "limit_usd": float(limit),
            },
        )


@dataclass(frozen=True)
class CostEstimator:
    """Estimates of paid work before it is queued; a placeholder provider costs nothing."""

    text_model: str | None
    image_model: str | None
    image_size: str
    tts_model: str | None
    gemini_prices: GeminiPriceTable
    # Clips: Veo per generated second, the RunPod engines by GPU time (M25).
    video_pricing: VideoPricing
    # The music model when music is generated with a paid provider (None: free).
    music_model: str | None = None
    # M28: ElevenLabs' price per 1,000 characters when its real engine is on (None: free).
    elevenlabs_price_usd_per_1k_chars: float | None = None
    # M32: a script job makes a second text call (`SCRIPT_REVIEW_PASS`).
    script_review_pass: bool = False
    # M33: how hard text calls think: most calls, and the outline, script, and review.
    text_thinking_level: ThinkingLevel = "low"
    script_thinking_level: ThinkingLevel = "low"

    @classmethod
    def free(cls) -> "CostEstimator":
        """Every provider a placeholder: nothing costs anything (tests, the CLI)."""
        return cls(
            text_model=None,
            image_model=None,
            image_size="1K",
            tts_model=None,
            gemini_prices={},
            video_pricing=VideoPricing(),
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "CostEstimator":
        return cls(
            text_model=settings.gemini_text_model if settings.text_provider == "gemini" else None,
            image_model=(
                settings.gemini_image_model if settings.image_provider == "gemini" else None
            ),
            image_size=settings.gemini_image_size,
            tts_model=settings.gemini_tts_model if settings.tts_provider == "gemini" else None,
            gemini_prices=settings.gemini_prices,
            video_pricing=VideoPricing.from_settings(settings),
            music_model=(
                settings.gemini_music_model if settings.music_provider == "gemini" else None
            ),
            elevenlabs_price_usd_per_1k_chars=(
                settings.elevenlabs_price_usd_per_1k_chars
                if settings.elevenlabs_engine == "elevenlabs"
                else None
            ),
            script_review_pass=settings.script_review_pass,
            text_thinking_level=settings.gemini_text_thinking_level,
            script_thinking_level=settings.gemini_script_thinking_level,
        )

    def _tokens(self, model: str, units: dict[str, int], kind: CostKind) -> Decimal:
        return token_cost(
            Usage(kind=kind, provider="gemini", model=model, units=units), self.gemini_prices
        )

    def text(
        self, *, input_chars: int, output_tokens: int, calls: int = 1, is_script: bool = False
    ) -> Decimal:
        """A text call; `is_script`: the outline, script, or review (M33: its own thinking
        level)."""
        if self.text_model is None:
            return Decimal(0)
        level = self.script_thinking_level if is_script else self.text_thinking_level
        units = {
            "input_tokens": input_chars // _CHARS_PER_TOKEN + _TEXT_OVERHEAD_TOKENS,
            "output_tokens": output_tokens,
            "thought_tokens": THINKING_TOKENS[level],
        }
        return self._tokens(self.text_model, units, CostKind.text) * calls

    def image(self, *, prompt_chars: int, reference_images: int = 0, count: int = 1) -> Decimal:
        if self.image_model is None:
            return Decimal(0)
        image_tokens = _IMAGE_TOKENS.get(self.image_size, _IMAGE_TOKENS["1K"])
        units = {
            "input_tokens": prompt_chars // _CHARS_PER_TOKEN
            + reference_images * _REFERENCE_IMAGE_TOKENS,
            "output_tokens": image_tokens,
            "output_image_tokens": image_tokens,
        }
        return self._tokens(self.image_model, units, CostKind.image) * count

    def tts(
        self,
        *,
        text_chars: int,
        count: int = 1,
        provider: TtsProviderName = TtsProviderName.gemini,
    ) -> Decimal:
        if provider is TtsProviderName.elevenlabs:
            # Billed per character sent, audio tags included (M28).
            if self.elevenlabs_price_usd_per_1k_chars is None:
                return Decimal(0)
            characters = text_chars + _AUDIO_TAG_CHARS
            return character_cost_usd(characters, self.elevenlabs_price_usd_per_1k_chars) * count
        if self.tts_model is None:
            return Decimal(0)
        seconds = max(1, math.ceil(text_chars / _SPEECH_CHARS_PER_SECOND))
        audio_tokens = seconds * _AUDIO_TOKENS_PER_SECOND
        units = {
            "input_tokens": text_chars // _CHARS_PER_TOKEN + 50,
            "output_tokens": audio_tokens,
            "output_audio_tokens": audio_tokens,
        }
        return self._tokens(self.tts_model, units, CostKind.tts) * count

    def music(self) -> Decimal:
        """One generated clip or song."""
        if self.music_model is None:
            return Decimal(0)
        return request_cost(self.music_model, self.gemini_prices)

    def video(self, *, provider: VideoProviderName, output_ms: int, segments: int = 1) -> Decimal:
        """A clip of `output_ms` in `segments` equal segments made by `provider` (the
        placeholder costs nothing)."""
        return self.video_pricing.estimate(provider, output_ms=output_ms, segments=segments)

    def ambience(self, *, provider: AmbienceProviderName, output_ms: int) -> Decimal:
        """M31: the sound of a clip of `output_ms` (the placeholder costs nothing)."""
        return self.video_pricing.ambience_estimate(provider, output_ms=output_ms)


# --- Reserving the budget of queued jobs -----------------------------------------------------

# Rough answer sizes (tokens) of the text jobs.
_SCRIPT_TOKENS_PER_SCENE = 150
# M33: the outline's lines (a hook, beats, a landing, one line per scene).
_OUTLINE_TOKENS = 150
_OUTLINE_TOKENS_PER_SCENE = 30
_DRAFT_OUTPUT_TOKENS = 600
_REWRITE_OUTPUT_TOKENS = 1500
_PUBLISH_KIT_OUTPUT_TOKENS = 1200
_SUGGESTION_OUTPUT_TOKENS = 700
_MOTION_PROMPT_OUTPUT_TOKENS = 200
# Character regions (M26): a few boxes as JSON.
_REGIONS_OUTPUT_TOKENS = 250
# M32: the image check's issues (a few short sentences).
_IMAGE_ISSUES_OUTPUT_TOKENS = 200
# Room for the audio tags sent before an ElevenLabs text (two tags).
_AUDIO_TAG_CHARS = 32
# A turnaround view or an episode scene sends reference images; narration scenes one.
_EPISODE_REFERENCE_IMAGES = 7
_SCENE_REFERENCE_IMAGES = 1


def regions_estimate(estimator: CostEstimator) -> Decimal:
    """A `detect_character_regions` call (M26): one image with the shown characters' looks."""
    return estimator.text(
        input_chars=1500 + _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_REGIONS_OUTPUT_TOKENS,
    )


def scene_image_estimate(
    estimator: CostEstimator, *, prompt_chars: int, is_episode: bool, candidates: int = 1
) -> Decimal:
    """A `generate_image` job: one image (M33: or two candidates) with its references."""
    references = _EPISODE_REFERENCE_IMAGES if is_episode else _SCENE_REFERENCE_IMAGES
    return estimator.image(prompt_chars=prompt_chars, reference_images=references) * candidates


# Gemini counts 32 tokens per second of audio input (Gemini API "Audio understanding").
_AUDIO_INPUT_TOKENS_PER_SECOND = 32
_SPEECH_CHECK_PROMPT_CHARS = 1200
# The transcript: about three words a second, two tokens each, and some slack.
_TRANSCRIPT_TOKENS_PER_SECOND = 8


def speech_check_estimate(estimator: CostEstimator, duration_ms: int) -> Decimal:
    """M33: a `review_audio` call: the speech file in, its transcript out."""
    seconds = max(1, -(-duration_ms // 1000))
    return estimator.text(
        input_chars=_SPEECH_CHECK_PROMPT_CHARS
        + seconds * _AUDIO_INPUT_TOKENS_PER_SECOND * _CHARS_PER_TOKEN,
        output_tokens=seconds * _TRANSCRIPT_TOKENS_PER_SECOND + 50,
    )


def image_review_estimate(estimator: CostEstimator) -> Decimal:
    """A `review_scene_image` call (M32): the image, what it should show, the issues, and
    the boxes."""
    return estimator.text(
        # M33: the checked image and up to MAX_REVIEW_REFERENCES identity references.
        input_chars=3000 + (1 + MAX_REVIEW_REFERENCES) * _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_REGIONS_OUTPUT_TOKENS + _IMAGE_ISSUES_OUTPUT_TOKENS,
    )


def clip_review_estimate(estimator: CostEstimator) -> Decimal:
    """A `review_clip` call (M33): the start image and CLIP_REVIEW_FRAMES frames, the motion
    asked for, and the issues."""
    return estimator.text(
        input_chars=2500 + (1 + CLIP_REVIEW_FRAMES) * _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_IMAGE_ISSUES_OUTPUT_TOKENS,
    )


# M33 Q7: the quality price line is worked out for one typical narration scene.
_TYPICAL_SPEECH_MS = 6000
_TYPICAL_NARRATION_CHARS = 90
_TYPICAL_IMAGE_PROMPT_CHARS = 900
_MOTION_PROMPT_INPUT_CHARS = 3000


@dataclass(frozen=True)
class QualityPrice:
    """What quality mode may add to a typical scene at most: every image fixed once, every
    voice redone once, and (M37) every clip repaired once (`extra_usd`); with two
    candidates, every image drawn twice too (`extra_with_candidates_usd`). The checks run
    either way and are in `scene_usd`."""

    scene_usd: Decimal
    extra_usd: Decimal
    extra_with_candidates_usd: Decimal

    def percent(self, extra: Decimal) -> int:
        if self.scene_usd <= 0:
            return 0
        return int((extra / self.scene_usd * 100).to_integral_value(ROUND_HALF_UP))


def quality_price(estimator: CostEstimator, *, ai_provider: VideoProviderName) -> QualityPrice:
    """The quality price line from the estimators (a scene with an AI clip)."""
    image = scene_image_estimate(
        estimator, prompt_chars=_TYPICAL_IMAGE_PROMPT_CHARS, is_episode=False
    ) + image_review_estimate(estimator)
    speech = estimator.tts(text_chars=_TYPICAL_NARRATION_CHARS) + speech_check_estimate(
        estimator, _TYPICAL_SPEECH_MS
    )
    motion_prompt = estimator.text(
        input_chars=_MOTION_PROMPT_INPUT_CHARS + _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_MOTION_PROMPT_OUTPUT_TOKENS,
    )
    clip = estimator.video(
        provider=ai_provider, output_ms=_TYPICAL_SPEECH_MS + CLIP_PADDING_MS
    ) + clip_review_estimate(estimator)
    # M37: one automatic repair of a clip someone walked into (a new clip and its check).
    extra = image + speech + clip
    return QualityPrice(
        scene_usd=image + speech + motion_prompt + clip,
        extra_usd=extra,
        extra_with_candidates_usd=extra + image,
    )


def photo_description_estimate(estimator: CostEstimator, photo_count: int) -> Decimal:
    """A `describe_character_photos` call (M29): the user's photos and a short draft."""
    return estimator.text(
        input_chars=1500 + photo_count * _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_DRAFT_OUTPUT_TOKENS,
    )


def design_description_estimate(estimator: CostEstimator) -> Decimal:
    """A `describe_character_design` call (M34b): one design image and a short look."""
    return estimator.text(
        input_chars=1200 + _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
        output_tokens=_DRAFT_OUTPUT_TOKENS,
    )


async def estimate_job(session: AsyncSession, job: Job, estimator: CostEstimator) -> Decimal:
    """What a queued job's paid calls should cost, from what it will send."""
    from app.db.models.asset import (
        AudioAsset,
        CharacterDesignAsset,
        ImageAsset,
        LineAudioAsset,
    )

    payload = job.payload
    tts_provider = TtsProviderName(str(payload.get("tts_provider") or TtsProviderName.gemini))
    match job.job_type:
        case JobType.generate_script:
            project = await session.get(Project, job.project_id) if job.project_id else None
            scenes = 20
            topic_chars = len(project.topic) if project is not None else 500
            draft = estimator.text(
                input_chars=topic_chars + 2000,
                output_tokens=scenes * _SCRIPT_TOKENS_PER_SCENE,
                is_script=True,
            )
            if payload.get("keep_wording"):
                # The user's own words: only the image prompts are written.
                return draft
            # M33: the outline first; M32: the review pass reads the draft and writes it
            # again.
            outline = estimator.text(
                input_chars=topic_chars + 2000,
                output_tokens=_OUTLINE_TOKENS + scenes * _OUTLINE_TOKENS_PER_SCENE,
                is_script=True,
            )
            return outline + (draft * 2 if estimator.script_review_pass else draft)
        case JobType.generate_image:
            image = await session.get(ImageAsset, job.target_id) if job.target_id else None
            prompt_chars = len(image.prompt_snapshot or "") if image is not None else 1000
            project = await session.get(Project, job.project_id) if job.project_id else None
            return scene_image_estimate(
                estimator,
                prompt_chars=prompt_chars,
                is_episode=project is not None and project.is_cartoon,
                # M33: two candidates are two images.
                candidates=2 if payload.get("candidates") == 2 else 1,
            )
        case JobType.generate_character_design:
            design = (
                await session.get(CharacterDesignAsset, job.target_id) if job.target_id else None
            )
            prompt_chars = len(design.prompt_snapshot or "") if design is not None else 1000
            return estimator.image(prompt_chars=prompt_chars, reference_images=4)
        case JobType.generate_audio:
            audio = await session.get(AudioAsset, job.target_id) if job.target_id else None
            return estimator.tts(
                text_chars=len(audio.prompt_snapshot or "") if audio else 200,
                provider=tts_provider,
            )
        case JobType.generate_line_audio:
            line_audio = await session.get(LineAudioAsset, job.target_id) if job.target_id else None
            chars = len(line_audio.prompt_snapshot or "") if line_audio is not None else 200
            return estimator.tts(text_chars=chars, provider=tts_provider)
        case JobType.dub_project:
            return estimator.text(input_chars=6000, output_tokens=_PUBLISH_KIT_OUTPUT_TOKENS)
        case JobType.write_publish_kit:
            return estimator.text(input_chars=6000, output_tokens=_PUBLISH_KIT_OUTPUT_TOKENS)
        case JobType.generate_thumbnail:
            return estimator.image(prompt_chars=800, reference_images=1)
        case JobType.preview_voice | JobType.sample_voice:
            return estimator.tts(
                text_chars=len(str(payload.get("text", ""))), provider=tts_provider
            )
        case JobType.design_voice:
            return estimator.tts(text_chars=len(str(payload.get("sample_text", ""))))
        case JobType.draft_character:
            return estimator.text(input_chars=4000, output_tokens=_DRAFT_OUTPUT_TOKENS)
        case JobType.rewrite_scene:
            return estimator.text(input_chars=4000, output_tokens=_REWRITE_OUTPUT_TOKENS)
        case JobType.suggest_voices:
            return estimator.text(
                input_chars=6000, output_tokens=_SUGGESTION_OUTPUT_TOKENS
            ) + estimator.tts(
                text_chars=160, count=int(payload.get("count", 3)), provider=tts_provider
            )
        case JobType.generate_motion_prompts:
            scenes = len(payload.get("scene_ids", [])) or 1
            return (
                estimator.text(
                    input_chars=3000 + _REFERENCE_IMAGE_TOKENS * _CHARS_PER_TOKEN,
                    output_tokens=_MOTION_PROMPT_OUTPUT_TOKENS,
                )
                * scenes
            )
        case JobType.detect_character_regions:
            return regions_estimate(estimator)
        case JobType.review_scene_image:
            return image_review_estimate(estimator)
        case JobType.review_clip:
            return clip_review_estimate(estimator)
        case JobType.review_audio:
            return speech_check_estimate(estimator, int(payload.get("duration_ms", 10_000)))
        case JobType.describe_character_photos:
            return photo_description_estimate(estimator, int(payload.get("photo_count", 3)))
        case JobType.describe_character_design:
            return design_description_estimate(estimator)
        case JobType.generate_clip | JobType.generate_music | JobType.generate_ambience:
            # Estimated when queued, with the price the user saw (`expected_cost_usd`).
            return Decimal(job.estimated_cost_usd or 0)
        case (
            JobType.render_video
            | JobType.export_series_zip
            | JobType.render_compilation
            | JobType.restore_ambience
            | JobType.import_music
            | JobType.make_camera_clip
            | JobType.trim_clip
            | JobType.import_clip
            | JobType.import_character_photo
            | JobType.render_short
        ):
            # ffmpeg only: nothing is paid.
            return Decimal(0)


async def reserve(
    session: AsyncSession,
    series: Series | None,
    jobs: Sequence[Job],
    estimator: CostEstimator,
) -> Decimal:
    """Estimate the new jobs (stored on each, so the budget counts them while they are
    queued or running) and refuse them past the series' spending limit (409
    `budget_exceeded`). Call before committing the jobs. Returns the total estimate."""
    estimates = [await estimate_job(session, job, estimator) for job in jobs]
    total = sum(estimates, Decimal(0))
    if not jobs:
        return total
    pricing = current_pricing()
    await session.flush()
    # Checked before the estimates are stored: the new jobs must not count as reserved too.
    await check_budget(
        session,
        series,
        total,
        owner_id=jobs[0].owner_id,
        credits=sum(
            pricing.job_credits(job.job_type, estimate)
            for job, estimate in zip(jobs, estimates, strict=True)
        ),
        exclude_job_ids=[job.id for job in jobs],
    )
    for job, estimate in zip(jobs, estimates, strict=True):
        job.estimated_cost_usd = estimate if estimate > 0 else None
    return total


# Every provider a placeholder: the default for services called without a real estimator.
FREE = CostEstimator.free()
