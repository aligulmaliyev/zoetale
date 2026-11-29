"""M32's high-risk parts: the speech pace a script is written with is measured only from
its owner's audio (the job runs outside a request, so no request scope filters it), and
the automatic image check is paid work, reserved within the series budget and never
queued past it."""

import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ClipSource, ContentStatus, ProjectStage, UserRole, UserStatus
from app.db.models.asset import ImageAsset
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.user import User
from app.services import image_review
from app.services.speech_rate import speech_rate
from app.services.spending import image_review_estimate
from app.storage.local import LocalStorage, image_path
from app.workers.handlers import JobContext, handle_review_scene_image
from tests.factories import (
    TEST_OWNER_ID,
    add_audio,
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import tiny_png
from tests.integration.series_support import save
from tests.integration.test_spending import PRICED


async def _project_with_audio(
    db_session: AsyncSession, owner_id: uuid.UUID, *, words: int, clips: int = 8
) -> Project:
    """A narration project (Kore, en-US) whose scenes have approved audio of `words`
    words lasting 4 s each."""
    project = make_project(ProjectStage.voiceover)
    project.owner_id = owner_id
    for _ in range(clips):
        scene = add_scene(project)
        audio = add_audio(scene, ContentStatus.approved)
        audio.prompt_snapshot = " ".join(["word"] * words)
        audio.duration_ms = 4000
    db_session.add(project)
    await db_session.flush()
    return project


async def test_the_speech_pace_is_measured_only_from_the_owners_audio(
    db_session: AsyncSession,
) -> None:
    stranger = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        role=UserRole.user,
        status=UserStatus.active,
    )
    db_session.add(stranger)
    await db_session.flush()
    # Same voice and language: only the owner tells them apart.
    mine = await _project_with_audio(db_session, TEST_OWNER_ID, words=12)
    theirs = await _project_with_audio(db_session, stranger.id, words=4)

    my_rate = await speech_rate(db_session, mine)
    their_rate = await speech_rate(db_session, theirs)

    # 12 words per 4 s from my 8 clips alone; theirs would pull it down.
    assert (my_rate.words_per_second, my_rate.samples) == (3.0, 8)
    # 1 word per second, clamped; my clips never count for them.
    assert (their_rate.words_per_second, their_rate.samples) == (1.5, 8)


async def test_too_little_audio_keeps_the_default_pace(db_session: AsyncSession) -> None:
    project = await _project_with_audio(db_session, TEST_OWNER_ID, words=12, clips=7)

    rate = await speech_rate(db_session, project)

    assert (rate.words_per_second, rate.samples) == (2.5, 0)


async def _episode_image(
    db_session: AsyncSession, storage: LocalStorage, limit: str
) -> tuple[Project, Scene, ImageAsset]:
    """An episode scene showing Ada and Bea (lip-synced), its new image waiting for review."""
    series = make_series()
    series.spending_limit_usd = Decimal(limit)
    ada = add_character(series, "Ada", "Kore")
    bea = add_character(series, "Bea", "Puck")
    episode = make_episode(series, [ada, bea], ProjectStage.storyboard)
    scene = add_cartoon_scene(episode, [ada, bea])
    scene.clip_source = ClipSource.lip_sync
    add_line(scene, ada)
    add_line(scene, bea)
    image = add_image(scene, ContentStatus.pending_approval)
    await save(db_session, series, episode)
    image.file_path = image_path(episode.id, scene.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()
    return episode, scene, image


async def test_the_image_check_is_reserved_within_the_budget_and_finds_the_boxes(
    db_session: AsyncSession, storage: LocalStorage, job_context: JobContext
) -> None:
    episode, scene, image = await _episode_image(db_session, storage, "5")

    job = await image_review.queue_review(db_session, episode, scene, image, estimator=PRICED)

    assert job is not None
    assert job.estimated_cost_usd == image_review_estimate(PRICED) > 0
    await db_session.flush()
    await handle_review_scene_image(db_session, job, job_context)
    # The runner commits what the handler saved.
    await db_session.flush()
    await db_session.refresh(image)
    assert image.review is not None
    assert [issue["code"] for issue in image.review["issues"]] == ["other"]
    assert image.character_regions is not None
    assert len(image.character_regions) == 2


async def test_past_the_budget_no_image_check_is_queued(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, scene, image = await _episode_image(db_session, storage, "0")

    job = await image_review.queue_review(db_session, episode, scene, image, estimator=PRICED)

    assert job is None
    assert image.review is None
