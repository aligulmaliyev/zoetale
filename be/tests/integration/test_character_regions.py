"""Character regions (M26) cost money: a detection is a paid text call, so it is reserved
against the series' spending limit, never queued past it, and never blocks the approval
that starts it by itself."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.db.enums import ClipSource, ContentStatus, JobType, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.storage.local import LocalStorage, image_path
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    make_episode,
    make_series,
)
from tests.fakes.providers import tiny_png
from tests.integration.series_support import save
from tests.integration.test_spending import PRICED


@pytest.fixture(autouse=True)
def priced(api_client: AsyncClient) -> None:
    api_client._transport.app.dependency_overrides[deps.get_cost_estimator] = (  # type: ignore[attr-defined]
        lambda: PRICED
    )


async def _two_characters_lip_sync(
    db_session: AsyncSession, storage: LocalStorage, limit: str
) -> tuple[Project, Scene]:
    """An episode scene showing Ada and Bea, lip-synced, its image waiting for review."""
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
    return episode, scene


async def _detections(db_session: AsyncSession, project: Project) -> list[Job]:
    return list(
        (
            await db_session.scalars(
                select(Job).where(
                    Job.project_id == project.id,
                    Job.job_type == JobType.detect_character_regions,
                )
            )
        ).all()
    )


async def test_approving_the_image_queues_a_detection_with_its_estimate_reserved(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, scene = await _two_characters_lip_sync(db_session, storage, "5")

    response = await api_client.post(f"/scenes/{scene.id}/image/approve")

    assert response.status_code == 200
    [job] = await _detections(db_session, episode)
    assert job.estimated_cost_usd is not None and job.estimated_cost_usd > 0
    assert scene.current_image is not None and job.target_id == scene.current_image.id


async def test_past_the_limit_the_approval_works_and_nothing_paid_is_queued(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    episode, scene = await _two_characters_lip_sync(db_session, storage, "0.0001")

    response = await api_client.post(f"/scenes/{scene.id}/image/approve")

    assert response.status_code == 200
    assert response.json()["current_image"]["status"] == "approved"
    assert await _detections(db_session, episode) == []


async def test_detect_again_past_the_limit_is_409(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    """Refused before the commit (the request's transaction is rolled back)."""
    _, scene = await _two_characters_lip_sync(db_session, storage, "0.0001")

    response = await api_client.post(f"/scenes/{scene.id}/image/regions/detect")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "budget_exceeded"
