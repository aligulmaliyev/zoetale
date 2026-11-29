"""The whole UI flow through the REST API and the real job runner.

Fake text/image providers; the TTS fake returns real MP3 tones, so a real MP4 is rendered
and streamed back with an HTTP Range request.
"""

from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.workers.handlers import JobContext
from app.workers.runner import JobRunner
from tests.integration.series_support import animate_through_api


async def _drain(runner: JobRunner) -> int:
    """Run queued jobs until none is left; returns how many ran."""
    count = 0
    while await runner.run_next() is not None:
        count += 1
    return count


async def _ok(response: Any, status_code: int = 200) -> dict[str, Any]:
    assert response.status_code == status_code, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_topic_to_approved_video_through_the_api(
    committed_api_client: AsyncClient,
    committed_sessionmaker: async_sessionmaker[AsyncSession],
    job_context: JobContext,
) -> None:
    api = committed_api_client
    runner = JobRunner(
        committed_sessionmaker,
        job_context,
        concurrency=2,
        poll_interval_seconds=0.01,
        max_attempts=3,
    )
    project = await _ok(
        await api.post(
            "/projects",
            json={
                "title": "Volcanoes",
                "topic": "How volcanoes work",
                "language": "en-US",
                "voice_name": "Kore",
                "aspect_ratio": "16:9",
                "target_duration_seconds": 20,
                "style_prompt": "watercolor",
            },
        ),
        201,
    )
    base = f"/projects/{project['id']}"

    # Stage 1: script.
    job = await _ok(await api.post(f"{base}/script/generate"), 202)
    active = await _ok(await api.get(f"{base}/jobs", params={"status": "active"}))
    assert [item["id"] for item in active["jobs"]] == [job["id"]]
    assert await _drain(runner) == 1
    assert (await _ok(await api.get(f"/jobs/{job['id']}")))["status"] == "succeeded"
    await _ok(await api.post(f"{base}/script/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "storyboard"

    # Stage 2: scene 1 first, then the rest with scene 1 as the reference.
    first = await _ok(await api.post(f"{base}/images/generate"), 202)
    assert first["is_awaiting_reference"] is True and len(first["jobs"]) == 1
    await _drain(runner)
    scenes = (await _ok(await api.get(base)))["scenes"]
    assert scenes[0]["current_image"]["status"] == "pending_approval"
    await _ok(await api.post(f"/scenes/{scenes[0]['id']}/image/approve"))
    rest = await _ok(await api.post(f"{base}/images/generate"), 202)
    assert rest["is_awaiting_reference"] is False
    assert len(rest["jobs"]) == len(scenes) - 1
    await _drain(runner)
    for scene in scenes[1:]:
        await _ok(await api.post(f"/scenes/{scene['id']}/image/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "voiceover"

    # Stage 3: voiceover.
    audio_jobs = await _ok(await api.post(f"{base}/audio/generate"), 202)
    assert len(audio_jobs["jobs"]) == len(scenes)
    await _drain(runner)
    for scene in scenes:
        await _ok(await api.post(f"/scenes/{scene['id']}/audio/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "animation"

    # Stage 4: animation (placeholder clips drawn with ffmpeg).
    await animate_through_api(api, str(project["id"]), lambda: _drain(runner))

    # Stage 5: render, approve, stream.
    render_job = await _ok(await api.post(f"{base}/render"), 202)
    await _drain(runner)
    assert (await _ok(await api.get(f"/jobs/{render_job['id']}")))["status"] == "succeeded"
    completed = await _ok(await api.post(f"{base}/render/approve"))
    assert completed["stage"] == "completed"
    render = completed["current_render"]
    assert render["status"] == "approved" and render["duration_ms"] > 0

    video = await api.get(render["file_url"], headers={"Range": "bytes=0-7"})
    assert video.status_code == 206
    assert video.content[4:8] == b"ftyp"

    image_provider_calls = job_context.image_provider.calls  # type: ignore[attr-defined]
    assert [call["has_reference"] for call in image_provider_calls] == [False] + [True] * (
        len(scenes) - 1
    )
