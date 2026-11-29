"""Export (M18): compilations (create, edit, render with title cards, approve, and what
makes their render draft) and the series ZIP, through the API and the job handlers."""

import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus, ProjectStage
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series, SeriesStyleImage
from app.media import title_cards
from app.media.ffmpeg import run_ffmpeg
from app.media.probe import probe_duration_ms
from app.media.title_cards import title_card_lines
from app.services import export_service
from app.storage.local import (
    LocalStorage,
    export_zip_path,
    render_path,
    render_subtitle_path,
    style_image_path,
)
from app.workers.handlers import JobContext, handle_export_series_zip, handle_render_compilation
from tests.factories import add_render, make_completed_episode, make_episode
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, run_job, save

EPISODE_SECONDS = 1.0


async def _episode_mp4(path: Path, seconds: float = EPISODE_SECONDS) -> None:
    """A real episode render: video and a tone, as the render makes them (H.264 + AAC)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=320x180:rate=30:duration={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        timeout_seconds=60,
    )


async def _give_render_file(storage: LocalStorage, episode: Project, *, srt: str | None) -> None:
    render = episode.current_render
    assert render is not None
    relative_path = render_path(episode.id, render.version)
    await _episode_mp4(storage.resolve(relative_path))
    render.file_path = relative_path
    render.duration_ms = int(EPISODE_SECONDS * 1000)
    if srt is not None:
        subtitle = render_subtitle_path(episode.id, render.version)
        await storage.write_text(subtitle, srt)
        render.subtitle_path = subtitle


def _completed_episode(
    series: Series, cast: list[Character], title: str, created_at: datetime
) -> Project:
    episode = make_episode(series, cast, ProjectStage.completed)
    episode.title = title
    episode.created_at = created_at
    add_render(episode, ContentStatus.approved)
    return episode


async def _series_with_episodes(
    db_session: AsyncSession, storage: LocalStorage
) -> tuple[Series, list[Project]]:
    """A series with three episodes: two completed (with real renders) and one in
    progress, created in that order."""
    series, first, ada, max_ = make_completed_episode()
    start = datetime(2026, 9, 1, tzinfo=UTC)
    first.title = "Quzu və canavar"
    first.created_at = start
    second = _completed_episode(series, [ada], "Second", start + timedelta(days=1))
    third = make_episode(series, [max_], ProjectStage.script)
    third.title = "Draft"
    third.created_at = start + timedelta(days=2)
    await save(db_session, series, first, second, third)
    await _give_render_file(storage, first, srt=None)
    await _give_render_file(storage, second, srt="1\n00:00:00,000 --> 00:00:00,800\nHi\n")
    await db_session.flush()
    return series, [first, second, third]


async def _run(db_session: AsyncSession, job_id: str, handler: Any, context: JobContext) -> Job:
    """Run a job's handler, then mark it finished as the runner would."""
    job = await run_job(db_session, job_id, handler, context)
    job.status = JobStatus.succeeded
    await db_session.flush()
    return job


async def _create(api: AsyncClient, series: Series, ids: list[uuid.UUID], **extra: Any) -> Any:
    return await api.post(
        f"/series/{series.id}/compilations",
        json={"title": "Best of", "project_ids": [str(item) for item in ids], **extra},
    )


# --- Compilations: create and edit --------------------------------------------------------


async def test_create_a_compilation_of_completed_episodes(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)

    body = body_of(await _create(api_client, series, [second.id, first.id]), 201)

    assert [item["project_id"] for item in body["episodes"]] == [str(second.id), str(first.id)]
    assert body["has_title_cards"] is True and body["title_card_seconds"] == 3
    assert body["is_ready_to_render"] is True and body["current_render"] is None
    listed = body_of(await api_client.get(f"/series/{series.id}/compilations"))
    assert [item["id"] for item in listed["compilations"]] == [body["id"]]


async def test_compilation_episodes_are_validated(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, (first, _, draft) = await _series_with_episodes(db_session, storage)
    other_series, other, _, _ = make_completed_episode()
    await save(db_session, other_series, other)

    assert (await _create(api_client, series, [])).status_code == 422
    assert (await _create(api_client, series, [first.id, first.id])).status_code == 422
    assert (await _create(api_client, series, [other.id])).status_code == 422
    not_completed = await _create(api_client, series, [first.id, draft.id])
    assert not_completed.status_code == 409
    assert "not completed" in not_completed.json()["error"]["message"]


async def test_editing_the_order_or_title_cards_makes_the_render_draft_but_not_the_title(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    compilation = body_of(await _create(api_client, series, [first.id, second.id]), 201)
    base = f"/compilations/{compilation['id']}"
    job = body_of(await api_client.post(f"{base}/render"), 202)

    generating = await api_client.patch(base, json={"has_title_cards": False})
    assert generating.status_code == 409
    await _run(db_session, job["id"], handle_render_compilation, job_context)
    render_id = body_of(await api_client.get(f"/series/{series.id}/compilations"))["compilations"][
        0
    ]["current_render"]["id"]
    body_of(await api_client.post(f"{base}/render/approve"))

    renamed = body_of(await api_client.patch(base, json={"title": "New name"}))
    assert renamed["invalidations"] == []
    assert renamed["compilation"]["current_render"]["status"] == "approved"
    reordered = body_of(
        await api_client.patch(base, json={"project_ids": [str(second.id), str(first.id)]})
    )
    assert [item["project_id"] for item in reordered["compilation"]["episodes"]] == [
        str(second.id),
        str(first.id),
    ]
    assert reordered["invalidations"] == [
        {
            "item_type": "compilation_render",
            "item_id": render_id,
            "reason": "compilation_edited",
            "project_id": None,
            "details": None,
        }
    ]
    assert reordered["compilation"]["current_render"]["status"] == "draft"
    removed = body_of(await api_client.patch(base, json={"project_ids": [str(second.id)]}))
    assert [item["project_id"] for item in removed["compilation"]["episodes"]] == [str(second.id)]


# --- Compilation render --------------------------------------------------------------------


async def test_render_a_compilation_with_title_cards_and_approve_it(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    style_id = uuid.uuid4()
    style_path = style_image_path(series.id, style_id, "image/png")
    await storage.write_bytes(style_path, tiny_png(64, 36))
    series.style_images.append(
        SeriesStyleImage(id=style_id, position=0, file_path=style_path, mime_type="image/png")
    )
    await db_session.flush()
    compilation = body_of(
        await _create(api_client, series, [first.id, second.id], title_card_seconds=1), 201
    )
    base = f"/compilations/{compilation['id']}"

    job = body_of(await api_client.post(f"{base}/render"), 202)
    assert job["job_type"] == "render_compilation" and job["series_id"] == str(series.id)
    assert (await api_client.post(f"{base}/render")).status_code == 409
    finished = await _run(db_session, job["id"], handle_render_compilation, job_context)

    assert finished.progress_percent == 100
    body = body_of(await api_client.get(f"/series/{series.id}/compilations"))["compilations"][0]
    render = body["current_render"]
    assert render["status"] == "pending_approval" and render["version"] == 1
    assert first.current_render is not None and second.current_render is not None
    assert render["render_snapshot"] == [
        str(first.current_render.id),
        str(second.current_render.id),
    ]
    # Two title cards of 1 s and two episodes of 1 s, at the series' 720p render size.
    video = storage.resolve(f"series/{series.id}/compilations/{compilation['id']}/v1.mp4")
    assert abs(await probe_duration_ms(video) - 4000) < 150
    assert render["duration_ms"] == await probe_duration_ms(video)
    assert not (video.parent / "tmp").exists()
    download = await api_client.get(render["file_url"], params={"download": True})
    assert download.status_code == 200
    assert 'filename="Best-of-v1.mp4"' in download.headers["content-disposition"]

    approved = body_of(await api_client.post(f"{base}/render/approve"))
    assert approved["current_render"]["status"] == "approved"


async def test_title_cards_use_the_episode_number_in_the_series(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cards: list[tuple[str, int, str]] = []

    def capture(language: str, number: int, title: str) -> list[str]:
        cards.append((language, number, title))
        return title_card_lines(language, number, title)

    monkeypatch.setattr(export_service, "title_card_lines", capture)
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    # Episode 2 first: its card still says "Episode 2", not its place in the compilation.
    compilation = body_of(
        await _create(api_client, series, [second.id, first.id], title_card_seconds=1), 201
    )

    job = body_of(await api_client.post(f"/compilations/{compilation['id']}/render"), 202)
    await _run(db_session, job["id"], handle_render_compilation, job_context)

    assert cards == [("en-US", 2, "Second"), ("en-US", 1, "Quzu və canavar")]


async def test_title_cards_without_drawtext_are_the_background_only(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(title_cards, "has_ffmpeg_filter", lambda name: name != "drawtext")
    series, (first, _, _) = await _series_with_episodes(db_session, storage)
    compilation = body_of(await _create(api_client, series, [first.id], title_card_seconds=1), 201)

    job = body_of(await api_client.post(f"/compilations/{compilation['id']}/render"), 202)
    await _run(db_session, job["id"], handle_render_compilation, job_context)

    body = body_of(await api_client.get(f"/series/{series.id}/compilations"))["compilations"][0]
    assert body["current_render"]["status"] == "pending_approval"
    assert abs(body["current_render"]["duration_ms"] - 2000) < 150


async def test_a_compilation_with_an_episode_in_progress_cannot_be_rendered(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    compilation = body_of(await _create(api_client, series, [first.id, second.id]), 201)
    body_of(await api_client.post(f"/projects/{second.id}/reopen"))

    listed = body_of(await api_client.get(f"/series/{series.id}/compilations"))["compilations"]
    assert listed[0]["is_ready_to_render"] is False
    response = await api_client.post(f"/compilations/{compilation['id']}/render")
    assert response.status_code == 409


# --- What makes a compilation render draft -------------------------------------------------


async def _approved_compilation(
    api: AsyncClient,
    db_session: AsyncSession,
    series: Series,
    ids: list[uuid.UUID],
    context: JobContext,
) -> dict[str, Any]:
    compilation = body_of(await _create(api, series, ids, has_title_cards=False), 201)
    job = body_of(await api.post(f"/compilations/{compilation['id']}/render"), 202)
    await _run(db_session, job["id"], handle_render_compilation, context)
    return body_of(await api.post(f"/compilations/{compilation['id']}/render/approve"))


async def test_reopening_an_included_episode_makes_the_compilation_render_draft(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    included = await _approved_compilation(api_client, db_session, series, [first.id], job_context)
    other = await _approved_compilation(api_client, db_session, series, [second.id], job_context)

    reopened = body_of(await api_client.post(f"/projects/{first.id}/reopen"))

    assert {
        "item_type": "compilation_render",
        "item_id": included["current_render"]["id"],
        "reason": "episode_changed",
        "project_id": None,
        "details": None,
    } in reopened["invalidations"]
    listed = {
        item["id"]: item
        for item in body_of(await api_client.get(f"/series/{series.id}/compilations"))[
            "compilations"
        ]
    }
    assert listed[included["id"]]["current_render"]["status"] == "draft"
    assert listed[other["id"]]["current_render"]["status"] == "approved"


async def test_an_episode_cannot_be_reopened_while_its_compilation_renders(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, (first, _, _) = await _series_with_episodes(db_session, storage)
    compilation = body_of(await _create(api_client, series, [first.id]), 201)
    body_of(await api_client.post(f"/compilations/{compilation['id']}/render"), 202)

    response = await api_client.post(f"/projects/{first.id}/reopen")

    assert response.status_code == 409
    assert (await api_client.get(f"/projects/{first.id}")).json()["stage"] == "completed"


async def test_deleting_an_included_episode_removes_it_and_makes_the_render_draft(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    compilation = await _approved_compilation(
        api_client, db_session, series, [first.id, second.id], job_context
    )

    series_id, second_id = series.id, second.id
    assert (await api_client.delete(f"/projects/{first.id}")).status_code == 204

    db_session.expire_all()
    body = body_of(await api_client.get(f"/series/{series_id}/compilations"))["compilations"][0]
    assert body["id"] == compilation["id"]
    assert [item["project_id"] for item in body["episodes"]] == [str(second_id)]
    assert body["current_render"]["status"] == "draft"


async def test_delete_a_compilation_and_its_files(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, _, _) = await _series_with_episodes(db_session, storage)
    compilation = await _approved_compilation(
        api_client, db_session, series, [first.id], job_context
    )
    folder = storage.resolve(f"series/{series.id}/compilations/{compilation['id']}")
    assert folder.is_dir()

    assert (await api_client.delete(f"/compilations/{compilation['id']}")).status_code == 204

    assert not folder.exists()
    assert body_of(await api_client.get(f"/series/{series.id}/compilations")) == {
        "compilations": []
    }


# --- Series ZIP -------------------------------------------------------------------------------


async def _give_rebuildable_subtitles(storage: LocalStorage, episode: Project) -> None:
    """Media rows so an older render's SRT can be rebuilt from its scenes (paths and
    durations; only the line SRT files are read)."""
    for scene in episode.scenes:
        clip = scene.current_clip
        assert clip is not None
        clip.file_path, clip.duration_ms = "unused.mp4", 3000
        for line in scene.lines:
            audio = line.current_audio
            assert audio is not None
            audio.file_path, audio.duration_ms = "unused.mp3", 1000
            audio.subtitle_path = f"projects/{episode.id}/lines/{line.id}.srt"
            await storage.write_text(
                audio.subtitle_path, f"1\n00:00:00,000 --> 00:00:01,000\n{line.text}\n"
            )


async def test_zip_of_every_completed_episode_with_subtitles(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, (first, second, _) = await _series_with_episodes(db_session, storage)
    await _give_rebuildable_subtitles(storage, first)
    await db_session.flush()

    job = body_of(await api_client.post(f"/series/{series.id}/exports/zip"), 202)
    assert job["job_type"] == "export_series_zip"
    assert (await api_client.post(f"/series/{series.id}/exports/zip")).status_code == 409
    finished = await _run(db_session, job["id"], handle_export_series_zip, job_context)
    await db_session.flush()

    assert finished.result == {
        "file_name": "Test-series-episodes.zip",
        "episode_count": 2,
        "size_bytes": storage.resolve(export_zip_path(series.id, finished.id)).stat().st_size,
    }
    response = await api_client.get(f"/series/{series.id}/exports/{job['id']}/file")
    assert response.status_code == 200
    assert 'filename="Test-series-episodes.zip"' in response.headers["content-disposition"]
    zip_path = storage.resolve(export_zip_path(series.id, finished.id))
    with zipfile.ZipFile(zip_path) as archive:
        infos = {info.filename: info for info in archive.infolist()}
        assert sorted(infos) == [
            "01 - Quzu-və-canavar.mp4",
            "01 - Quzu-və-canavar.srt",
            "02 - Second.mp4",
            "02 - Second.srt",
        ]
        assert all(info.compress_type == zipfile.ZIP_STORED for info in infos.values())
        assert archive.read("02 - Second.srt").decode() == "1\n00:00:00,000 --> 00:00:00,800\nHi\n"
        rebuilt = archive.read("01 - Quzu-və-canavar.srt").decode()
        assert "Ada: Hello." in rebuilt and "\n2\n" in rebuilt
        assert (
            archive.read("02 - Second.mp4")
            == storage.resolve(render_path(second.id, 1)).read_bytes()
        )


async def test_a_new_zip_replaces_the_older_one(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, _ = await _series_with_episodes(db_session, storage)
    paths = []
    for _attempt in range(2):
        job = body_of(await api_client.post(f"/series/{series.id}/exports/zip"), 202)
        finished = await _run(db_session, job["id"], handle_export_series_zip, job_context)
        paths.append(storage.resolve(export_zip_path(series.id, finished.id)))

    assert not paths[0].exists() and paths[1].exists()
    old = paths[0].stem
    response = await api_client.get(f"/series/{series.id}/exports/{old}/file")
    assert response.status_code == 404


async def test_zip_needs_a_completed_episode(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, episode, _, _ = make_completed_episode()
    episode.stage = ProjectStage.render
    await save(db_session, series, episode)

    response = await api_client.post(f"/series/{series.id}/exports/zip")

    assert response.status_code == 409


async def test_an_unknown_export_file_is_404(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, _ = await _series_with_episodes(db_session, storage)

    response = await api_client.get(f"/series/{series.id}/exports/{uuid.uuid4()}/file")

    assert response.status_code == 404
