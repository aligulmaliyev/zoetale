"""Vertical shorts cut from a project's render, and word captions on a render."""

import asyncio
import json

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.media.ffmpeg import run_ffmpeg, run_media_tool
from app.storage.local import LocalStorage, render_path, render_subtitle_path
from app.workers.handlers import JobContext, handle_render_short
from tests.factories import make_completed_project
from tests.integration.series_support import body_of, run_job

SRT = (
    "1\n00:00:00,000 --> 00:00:04,000\nScene one.\n\n"
    "2\n00:00:04,000 --> 00:00:09,000\nScene two speaks.\n\n"
    "3\n00:00:09,000 --> 00:00:12,000\nScene three.\n"
)


async def _render_file(storage: LocalStorage, relative_path: str) -> None:
    output = storage.resolve(relative_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=30:duration=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:duration=12",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(output),
        ],
        timeout_seconds=60,
    )


async def test_a_short_of_two_scenes_is_vertical_and_as_long_as_they_are(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project = make_completed_project(scene_count=3)
    db_session.add(project)
    await db_session.flush()
    render = project.current_render
    assert render is not None
    render.file_path = render_path(project.id, 1)
    render.subtitle_path = render_subtitle_path(project.id, 1)
    bounds = [(0, 4000), (4000, 9000), (9000, 12000)]
    render.scene_timeline = [
        {"scene_id": str(scene.id), "start_ms": start, "end_ms": end}
        for scene, (start, end) in zip(project.scenes, bounds, strict=True)
    ]
    await _render_file(storage, render.file_path)
    await storage.write_text(render.subtitle_path, SRT)
    await db_session.flush()

    job = body_of(
        await api_client.post(
            f"/projects/{project.id}/shorts",
            json={"scene_ids": [str(project.scenes[2].id), str(project.scenes[1].id)]},
        ),
        202,
    )
    await run_job(db_session, job["id"], handle_render_short, job_context)

    (short,) = body_of(await api_client.get(f"/projects/{project.id}/shorts"))["shorts"]
    assert short["status"] == "pending_approval"
    assert 7800 <= short["duration_ms"] <= 8200
    served = await api_client.get(short["file_url"])
    assert served.status_code == 200
    local = storage.resolve(f"projects/{project.id}/shorts/{short['id']}.mp4")
    size = await run_media_tool(
        "ffprobe",
        [
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(local),
        ],
        timeout_seconds=30,
    )
    video = json.loads(size)["streams"][0]
    assert (video["width"], video["height"]) == (720, 1280)

    deleted = await api_client.delete(f"/shorts/{short['id']}")
    assert deleted.status_code == 204
    assert not await asyncio.to_thread(local.exists)


async def test_a_short_needs_a_render_with_its_timeline(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_completed_project(scene_count=3)
    db_session.add(project)
    await db_session.flush()
    assert project.current_render is not None
    project.current_render.file_path = "projects/x/renders/v1.mp4"
    await db_session.flush()

    old_render = await api_client.post(
        f"/projects/{project.id}/shorts", json={"scene_ids": [str(project.scenes[0].id)]}
    )

    assert old_render.status_code == 409
    assert "render the video again" in old_render.json()["error"]["message"]
