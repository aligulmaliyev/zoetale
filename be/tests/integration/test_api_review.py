"""Reviewing in bulk: approving everything waiting at once, and the review queue."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from tests.factories import (
    add_audio,
    add_cartoon_scene,
    add_character,
    add_clip,
    add_image,
    add_line,
    add_line_audio,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.integration.series_support import body_of, save

CS = ContentStatus
MISSING_ID = uuid.uuid4()


async def test_approves_every_pending_image_and_leaves_the_rest(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.storyboard)
    statuses = [CS.pending_approval, CS.pending_approval, CS.generating, CS.failed, CS.approved]
    for status in statuses:
        add_image(add_scene(project), status)
    await save(db_session, project)

    body = body_of(await api_client.post(f"/projects/{project.id}/images/approve"))

    assert [scene["current_image"]["status"] for scene in body["scenes"]] == [
        "approved",
        "approved",
        "generating",
        "failed",
        "approved",
    ]


async def test_nothing_to_approve_is_409(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.animation)
    scene = add_scene(project)
    add_image(scene, CS.approved)
    add_audio(scene, CS.draft)
    await save(db_session, project)

    for kind in ("images", "audio", "clips"):
        response = await api_client.post(f"/projects/{project.id}/{kind}/approve")
        assert response.status_code == 409, kind


async def test_approving_all_audio_keeps_the_clip_rule_of_single_approvals(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    for duration_ms in (4500, 9000):
        scene = add_scene(project)
        add_image(scene, CS.approved)
        audio = add_audio(scene, CS.pending_approval)
        audio.duration_ms = duration_ms
        add_clip(scene, CS.approved, segment_seconds=[6], target_duration_ms=6000)
    await save(db_session, project)

    body = body_of(await api_client.post(f"/projects/{project.id}/audio/approve"))

    assert [scene["current_audio"]["status"] for scene in body["scenes"]] == ["approved"] * 2
    # 6 s slowed at most 1.15x covers 4.5 s of speech, not 9 s.
    assert [scene["current_clip"]["status"] for scene in body["scenes"]] == ["approved", "draft"]


async def test_approving_all_audio_of_an_episode_approves_its_line_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    hero = add_character(series, "Mira")
    episode = make_episode(series, [hero], ProjectStage.voiceover)
    first = add_cartoon_scene(episode, [hero])
    second = add_cartoon_scene(episode, [hero])
    add_line_audio(add_line(first, hero), CS.pending_approval)
    add_line_audio(add_line(first, None), CS.approved)
    add_line_audio(add_line(second, hero), CS.pending_approval)
    add_line_audio(add_line(second, hero), CS.generating)
    await save(db_session, series, episode)

    body = body_of(await api_client.post(f"/projects/{episode.id}/audio/approve"))

    statuses = [
        [line["current_audio"]["status"] for line in scene["lines"]] for scene in body["scenes"]
    ]
    assert statuses == [["approved", "approved"], ["approved", "generating"]]


async def test_approves_every_pending_clip(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.animation)
    for status in (CS.pending_approval, CS.approved, CS.pending_approval):
        scene = add_scene(project)
        add_image(scene, CS.approved)
        add_audio(scene, CS.approved)
        add_clip(scene, status)
    await save(db_session, project)

    body = body_of(await api_client.post(f"/projects/{project.id}/clips/approve"))

    assert {scene["current_clip"]["status"] for scene in body["scenes"]} == {"approved"}


async def test_a_missing_project_is_404(api_client: AsyncClient) -> None:
    for kind in ("images", "audio", "clips"):
        response = await api_client.post(f"/projects/{MISSING_ID}/{kind}/approve")
        assert response.status_code == 404, kind


async def test_the_review_queue_lists_what_waits_across_projects_and_episodes(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    waiting = make_project(ProjectStage.storyboard)
    add_image(add_scene(waiting), CS.pending_approval)
    done = make_project(ProjectStage.storyboard)
    add_image(add_scene(done), CS.approved)
    series = make_series()
    hero = add_character(series, "Mira")
    episode = make_episode(series, [hero], ProjectStage.voiceover)
    add_line_audio(add_line(add_cartoon_scene(episode, [hero]), hero), CS.pending_approval)
    await save(db_session, waiting, done, series, episode)

    body = body_of(await api_client.get("/review-queue"))

    by_id = {item["id"]: item for item in body["projects"]}
    assert set(by_id) == {str(waiting.id), str(episode.id)}
    assert by_id[str(waiting.id)]["review_count"] == 1
    assert by_id[str(episode.id)]["series_id"] == str(series.id)
