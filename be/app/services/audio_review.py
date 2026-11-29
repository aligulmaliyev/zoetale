"""M33 Q4: checks of generated speech (scene audio and line audio), and quality mode's one
automatic redo (`plans/milestones/M33/M33-decisions.md` 11-13).

- **Pitch** (free): the audio job measures the new file's median F0 before taking its
  lock and compares it with the project's other approved current speech of the same voice
  (each one's stored measurement, or measured from its file). Flagged past
  `VOICE_PITCH_THRESHOLD_PERCENT`.
- **Speech** (a small paid text call, `review_audio`): a transcript of the file, never
  biased by the text, compared with the text (`media/speech_check.py`). Queued by the
  audio job in its own transaction, reserved, skipped past the budget.
- **Redo** (quality mode only): once both checks are done, a flagged version that is
  current, waiting for review, and not a redo itself gets **one** regeneration
  (`redo_of`), reserved. The version records `redo_job_id` in the same transaction, so it
  is never queued twice. When the redo's checks are done the two are compared; the
  original, if better, is restored (the redo stays in the history).

Everything here is best effort: approval never depends on it, and a failed check never
touches the audio (the job has no target model).
"""

import asyncio
import logging
import statistics
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.errors import BudgetExceededError, FfmpegError, InvalidTransitionError
from app.media.ffmpeg import run_ffmpeg
from app.media.pitch import (
    build_decode_pcm_arguments,
    difference_percent,
    median_f0,
    samples_from_pcm,
)
from app.media.speech_check import compare_speech
from app.providers.base import SpeechCheckRequest, TextProvider
from app.services.asset_versions import restore_version
from app.services.job_service import create_job
from app.services.project_loading import get_project
from app.services.project_settings import effective_settings
from app.services.spending import CostEstimator, check_budget, reserve, speech_check_estimate
from app.services.state_machine import check_scenes_can_change
from app.services.voice_service import TtsProviders
from app.services.voiceover_service import start_speech_regeneration
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)

type Speech = AudioAsset | LineAudioAsset

_DECODE_TIMEOUT_SECONDS = 60
# A cut ending weighs as much as five differing words when two takes are compared.
_CUT_OFF_SCORE = 5


@dataclass(frozen=True)
class AudioReviewSettings:
    """What the audio job and the check need beyond the providers."""

    is_enabled: bool = True
    threshold_percent: float = 20.0


@dataclass(frozen=True)
class PitchSource:
    """Approved speech the new file is compared with: its stored median, or its file."""

    median_hz: float | None
    file_path: str


def speech_names(project: Project) -> list[str]:
    """M37: the names its speech says that the check may mishear: the cast's (an episode's,
    or a narration project's library characters) and the recurring subjects'."""
    return [member.name for member in project.scene_cast] + [
        str(subject.get("name", "")) for subject in project.recurring_subjects or []
    ]


async def measure_pitch(data: bytes) -> float | None:
    """The median F0 of an audio file, or None (silence, or a file ffmpeg cannot read)."""
    try:
        pcm = await run_ffmpeg(
            build_decode_pcm_arguments(),
            timeout_seconds=_DECODE_TIMEOUT_SECONDS,
            input_bytes=data,
        )
    except FfmpegError as error:
        logger.warning("Pitch not measured: %s", error)
        return None
    return await asyncio.to_thread(median_f0, samples_from_pcm(pcm))


def stored_median(asset: Speech) -> float | None:
    pitch = (asset.review or {}).get("pitch") or {}
    value = pitch.get("median_hz")
    return float(value) if isinstance(value, int | float) else None


def pitch_sources(project: Project, asset: Speech) -> list[PitchSource]:
    """The project's other approved current speech with the same voice: narration, the
    other scenes' audio; episodes, the other lines spoken with the same voice."""
    others: list[Speech | None]
    if isinstance(asset, AudioAsset):
        others = [scene.current_audio for scene in project.scenes if scene.id != asset.scene_id]
    else:
        others = [
            line.current_audio
            for scene in project.scenes
            for line in scene.lines
            if line.id != asset.line_id
            and line.current_audio is not None
            and line.current_audio.voice_snapshot == asset.voice_snapshot
        ]
    return [
        PitchSource(median_hz=stored_median(other), file_path=other.file_path)
        for other in others
        if other is not None and other.status is ContentStatus.approved and other.file_path
    ]


async def reference_medians(sources: list[PitchSource], storage: LocalStorage) -> list[float]:
    medians: list[float] = []
    for source in sources:
        median = source.median_hz
        if median is None:
            try:
                median = await measure_pitch(await storage.read_bytes(source.file_path))
            except OSError as error:
                logger.warning("Reference speech not read: %s", error)
        if median is not None:
            medians.append(median)
    return medians


def pitch_result(
    median_hz: float | None, references: list[float], threshold_percent: float
) -> dict[str, Any]:
    """What is stored as `review.pitch`: always the median (a later reference), and the
    comparison when there is something to compare with."""
    reference = statistics.median(references) if references and median_hz else None
    difference = difference_percent(median_hz, reference) if median_hz and reference else None
    return {
        "median_hz": round(median_hz, 1) if median_hz else None,
        "reference_hz": round(reference, 1) if reference else None,
        "reference_count": len(references),
        "difference_percent": round(difference, 1) if difference is not None else None,
        "is_flagged": difference is not None and difference > threshold_percent,
    }


async def after_speech_saved(
    session: AsyncSession,
    project: Project,
    asset: Speech,
    *,
    pitch: dict[str, Any],
    can_check_speech: bool,
    estimator: CostEstimator,
    tts_providers: TtsProviders,
    settings: AudioReviewSettings,
) -> None:
    """Called by the audio job under its lock once the version is saved (the caller
    commits): store the pitch, queue the speech check, and decide a redo if that was the
    last check."""
    review = dict(asset.review or {})
    review["pitch"] = pitch
    if can_check_speech:
        job = await _queue_speech_check(session, project, asset, estimator)
        if job is not None:
            review["speech_job_id"] = str(job.id)
        else:
            review["speech_skipped"] = "budget"
    asset.review = review
    await decide(
        session,
        project,
        asset,
        estimator=estimator,
        tts_providers=tts_providers,
        settings=settings,
    )


async def _queue_speech_check(
    session: AsyncSession, project: Project, asset: Speech, estimator: CostEstimator
) -> Job | None:
    estimate = speech_check_estimate(estimator, asset.duration_ms or 0)
    try:
        await check_budget(session, project.series, estimate, owner_id=project.owner_id)
    except BudgetExceededError as error:
        logger.info("Speech %s not checked: %s", asset.id, error.message)
        return None
    job = create_job(
        session,
        project,
        JobType.review_audio,
        target_id=asset.id,
        payload={
            "kind": "audio" if isinstance(asset, AudioAsset) else "line_audio",
            "language": effective_settings(project).language,
            "duration_ms": asset.duration_ms or 0,
        },
    )
    await reserve(session, project.series, [job], estimator)
    return job


async def _load_speech(session: AsyncSession, job: Job) -> Speech | None:
    model = AudioAsset if job.payload.get("kind") == "audio" else LineAudioAsset
    return await session.get(model, job.target_id, populate_existing=True)


async def review_audio(
    session: AsyncSession,
    job: Job,
    *,
    text_provider: TextProvider,
    storage: LocalStorage,
    estimator: CostEstimator,
    tts_providers: TtsProviders,
    settings: AudioReviewSettings,
) -> None:
    """The `review_audio` job: transcribe the file, compare it with its text, store the
    result on the version, then decide a redo (quality mode)."""
    if job.project_id is None or job.target_id is None:
        raise ValueError(f"Job {job.id} has no project or audio.")
    asset = await _load_speech(session, job)
    if asset is None or asset.file_path is None:
        return
    data = await storage.read_bytes(asset.file_path)
    expected = asset.prompt_snapshot or ""
    await session.commit()

    transcript = await text_provider.transcribe_speech(
        request=SpeechCheckRequest(
            audio=data,
            mime_type="audio/mpeg",
            language=str(job.payload.get("language", "")),
            expected_text=expected,
        )
    )

    project = await get_project(session, job.project_id, for_update=True)
    asset = await _load_speech(session, job)
    if asset is None:
        return
    comparison = compare_speech(
        expected,
        transcript.transcript,
        effective_settings(project).pronunciations,
        names=speech_names(project),
    )
    review = dict(asset.review or {})
    review["speech"] = {
        **comparison.stored(),
        "transcript": transcript.transcript[:2000],
        "job_id": str(job.id),
    }
    asset.review = review
    job.result = {
        "is_flagged": comparison.is_flagged,
        "differing_count": comparison.differing_count,
        **await decide(
            session,
            project,
            asset,
            estimator=estimator,
            tts_providers=tts_providers,
            settings=settings,
        ),
    }


def checks_done(review: dict[str, Any]) -> bool:
    """The pitch is measured, and the speech check has finished or will not run."""
    return "pitch" in review and ("speech" in review or "speech_job_id" not in review)


def is_flagged(review: dict[str, Any]) -> bool:
    pitch = review.get("pitch") or {}
    speech = review.get("speech") or {}
    return bool(pitch.get("is_flagged") or speech.get("is_flagged"))


def take_score(review: dict[str, Any], threshold_percent: float) -> float:
    """How bad a take is: the pitch difference in threshold units, plus the differing
    words, plus five for a cut ending."""
    pitch = review.get("pitch") or {}
    speech = review.get("speech") or {}
    difference = pitch.get("difference_percent") or 0
    return (
        float(difference) / threshold_percent
        + int(speech.get("differing_count", 0))
        + (_CUT_OFF_SCORE if speech.get("is_cut_off") else 0)
    )


async def decide(
    session: AsyncSession,
    project: Project,
    asset: Speech,
    *,
    estimator: CostEstimator,
    tts_providers: TtsProviders,
    settings: AudioReviewSettings,
) -> dict[str, Any]:
    """Once the version's checks are done: a redo chooses between itself and the
    original; any other flagged version in quality mode gets its one redo. Returns what
    happened (the job's result)."""
    review = dict(asset.review or {})
    if not checks_done(review):
        return {}
    if "redo_of" in review:
        return await _choose_take(session, project, asset, settings)
    if not (effective_settings(project).is_quality_mode and is_flagged(review)):
        return {}
    if (
        "redo_job_id" in review
        or "redo_skipped" in review
        or not asset.is_current
        or asset.status is not ContentStatus.pending_approval
    ):
        return {}
    return await _queue_redo(
        session, project, asset, estimator=estimator, tts_providers=tts_providers
    )


async def _queue_redo(
    session: AsyncSession,
    project: Project,
    asset: Speech,
    *,
    estimator: CostEstimator,
    tts_providers: TtsProviders,
) -> dict[str, Any]:
    review = dict(asset.review or {})
    try:
        check_scenes_can_change(project)
        tts_providers.check_available(effective_settings(project).tts_provider)
        # The redo costs what the original did (same text, voice, and provider).
        await check_budget(
            session,
            project.series,
            _speech_estimate(project, asset, estimator),
            owner_id=project.owner_id,
        )
    except InvalidTransitionError as error:
        skipped = "budget" if isinstance(error, BudgetExceededError) else "blocked"
        logger.info("Speech %s not redone automatically: %s", asset.id, error.message)
        asset.review = {**review, "redo_skipped": skipped}
        return {"redo_skipped": skipped}
    redo, job = await start_speech_regeneration(
        session, project, asset, tts_providers=tts_providers
    )
    redo.review = {"redo_of": str(asset.id)}
    job.payload = {**job.payload, "redo_of": str(asset.id)}
    await reserve(session, project.series, [job], estimator)
    asset.review = {**review, "redo_job_id": str(job.id)}
    return {"redo_job_id": str(job.id)}


def _speech_estimate(project: Project, asset: Speech, estimator: CostEstimator) -> Decimal:
    return estimator.tts(
        text_chars=len(asset.prompt_snapshot or ""),
        provider=effective_settings(project).tts_provider,
    )


async def _choose_take(
    session: AsyncSession, project: Project, redo: Speech, settings: AudioReviewSettings
) -> dict[str, Any]:
    """The redo's checks are done: the lower score wins (the redo wins a tie); a better
    original is restored, if neither was touched meanwhile. Decided once."""
    review = dict(redo.review or {})
    if "take" in review:
        return {}
    original_id = uuid.UUID(str(review["redo_of"]))
    original: Speech | None = (
        await session.get(AudioAsset, original_id, populate_existing=True)
        if isinstance(redo, AudioAsset)
        else await session.get(LineAudioAsset, original_id, populate_existing=True)
    )
    if original is None:
        return {}
    redo_score = take_score(review, settings.threshold_percent)
    original_score = take_score(original.review or {}, settings.threshold_percent)
    winner: Speech = original if original_score < redo_score else redo
    if winner is original:
        try:
            if not (
                redo.is_current
                and redo.status is ContentStatus.pending_approval
                and not original.is_current
                and original.status is ContentStatus.draft
            ):
                raise InvalidTransitionError("The user acted on the takes.")
            check_scenes_can_change(project)
            owner = _owner_of(project, original)
            await restore_version(session, project, owner, original)
        except InvalidTransitionError as error:
            logger.info("Redo %s kept: %s", redo.id, error.message)
            winner = redo
    for take, score in ((original, original_score), (redo, redo_score)):
        take.review = {
            **(take.review or {}),
            "take": {"score": round(score, 2), "is_chosen": take is winner},
        }
    return {"take_chosen": str(winner.id)}


def _owner_of(project: Project, asset: Speech) -> Any:
    if isinstance(asset, AudioAsset):
        return next(scene for scene in project.scenes if scene.id == asset.scene_id)
    return next(
        line for scene in project.scenes for line in scene.lines if line.id == asset.line_id
    )
