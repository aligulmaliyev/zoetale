"""M33 Q4 money rules: the speech check is reserved within the series budget and skipped past
it; quality mode's automatic redo is reserved, queued at most once per version (a rerun of
the check never queues another), never while quality mode is off, and never from a redo
(`plans/milestones/M33/M33-decisions.md` 12-13)."""

import uuid
from dataclasses import replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, ProjectStage, QualityMode
from app.db.models.asset import LineAudioAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.services import audio_review
from app.services.spending import speech_check_estimate
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage, line_audio_path
from app.workers.handlers import JobContext, handle_review_audio
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_line,
    add_line_audio,
    make_episode,
    make_series,
)
from tests.fakes.providers import FakeTextProvider
from tests.integration.series_support import save
from tests.integration.test_spending import PRICED

SETTINGS = audio_review.AudioReviewSettings(is_enabled=True, threshold_percent=20.0)
CALM_PITCH = audio_review.pitch_result(150.0, [152.0], SETTINGS.threshold_percent)


async def _line_audio(
    db_session: AsyncSession,
    storage: LocalStorage,
    *,
    limit: Decimal = Decimal(5),
    quality_mode: QualityMode = QualityMode.on,
    review: dict[str, object] | None = None,
) -> tuple[Project, LineAudioAsset]:
    series = make_series()
    series.spending_limit_usd = limit
    series.quality_mode = quality_mode
    ada = add_character(series, "Ada", "Kore")
    episode = make_episode(series, [ada], ProjectStage.voiceover)
    scene = add_cartoon_scene(episode, [ada])
    line = add_line(scene, ada, "The spring runs down the hill every morning.")
    audio = add_line_audio(line, ContentStatus.pending_approval)
    audio.prompt_snapshot = line.text
    audio.voice_snapshot = "Kore"
    audio.duration_ms = 3000
    audio.review = review
    await save(db_session, series, episode)
    audio.file_path = line_audio_path(episode.id, scene.id, line.id, 1)
    await storage.write_bytes(audio.file_path, b"mp3")
    await db_session.flush()
    return episode, audio


def _context(job_context: JobContext, tts_providers: TtsProviders, heard: str) -> JobContext:
    return replace(
        job_context,
        text_provider=FakeTextProvider(speech_transcript=heard),
        tts_providers=tts_providers,
        cost_estimator=PRICED,
        audio_review=SETTINGS,
    )


async def _saved(
    db_session: AsyncSession, project: Project, audio: LineAudioAsset, context: JobContext
) -> Job:
    """What the audio job does once the version is saved; returns the queued check."""
    await audio_review.after_speech_saved(
        db_session,
        project,
        audio,
        pitch=CALM_PITCH,
        can_check_speech=True,
        estimator=PRICED,
        tts_providers=context.tts_providers,
        settings=SETTINGS,
    )
    await db_session.flush()
    (check,) = await _jobs(db_session, project, JobType.review_audio)
    return check


async def _jobs(db_session: AsyncSession, project: Project, job_type: JobType) -> list[Job]:
    return list(
        await db_session.scalars(
            select(Job).where(Job.project_id == project.id, Job.job_type == job_type)
        )
    )


async def test_the_speech_check_is_reserved_and_a_cut_take_redone_once(
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tts_providers: TtsProviders,
) -> None:
    episode, audio = await _line_audio(db_session, storage)
    context = _context(job_context, tts_providers, heard="The spring runs")

    check = await _saved(db_session, episode, audio, context)
    assert check.estimated_cost_usd == speech_check_estimate(PRICED, 3000) > 0

    await handle_review_audio(db_session, check, context)
    await db_session.flush()

    await db_session.refresh(audio)
    assert audio.review is not None and audio.review["speech"]["is_cut_off"] is True
    (redo_job,) = await _jobs(db_session, episode, JobType.generate_line_audio)
    assert audio.review["redo_job_id"] == str(redo_job.id)
    assert redo_job.payload["redo_of"] == str(audio.id)
    assert redo_job.estimated_cost_usd is not None and redo_job.estimated_cost_usd > 0
    redo = await db_session.get(LineAudioAsset, redo_job.target_id)
    assert redo is not None and redo.review == {"redo_of": str(audio.id)}

    # A rerun of the check never queues a second redo.
    await handle_review_audio(db_session, check, context)
    await db_session.flush()
    assert len(await _jobs(db_session, episode, JobType.generate_line_audio)) == 1


async def test_a_redo_is_never_redone(
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tts_providers: TtsProviders,
) -> None:
    episode, audio = await _line_audio(db_session, storage, review={"redo_of": str(uuid.uuid4())})
    context = _context(job_context, tts_providers, heard="")

    check = await _saved(db_session, episode, audio, context)
    await handle_review_audio(db_session, check, context)
    await db_session.flush()

    await db_session.refresh(audio)
    assert audio.review is not None and "redo_job_id" not in audio.review
    assert await _jobs(db_session, episode, JobType.generate_line_audio) == []


async def test_with_quality_mode_off_nothing_is_redone(
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tts_providers: TtsProviders,
) -> None:
    episode, audio = await _line_audio(db_session, storage, quality_mode=QualityMode.off)
    context = _context(job_context, tts_providers, heard="")

    check = await _saved(db_session, episode, audio, context)
    await handle_review_audio(db_session, check, context)
    await db_session.flush()

    await db_session.refresh(audio)
    assert audio.review is not None and audio.review["speech"]["is_flagged"] is True
    assert audio.status is ContentStatus.pending_approval
    assert await _jobs(db_session, episode, JobType.generate_line_audio) == []


async def test_past_the_budget_neither_check_nor_redo_is_queued(
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tts_providers: TtsProviders,
) -> None:
    flagged = audio_review.pitch_result(110.0, [160.0], SETTINGS.threshold_percent)
    episode, audio = await _line_audio(db_session, storage, limit=Decimal(0))
    context = _context(job_context, tts_providers, heard="")

    await audio_review.after_speech_saved(
        db_session,
        episode,
        audio,
        pitch=flagged,
        can_check_speech=True,
        estimator=PRICED,
        tts_providers=context.tts_providers,
        settings=SETTINGS,
    )
    await db_session.flush()

    assert audio.review is not None and audio.review["speech_skipped"] == "budget"
    assert audio.review["redo_skipped"] == "budget"
    assert await _jobs(db_session, episode, JobType.review_audio) == []
    assert await _jobs(db_session, episode, JobType.generate_line_audio) == []
