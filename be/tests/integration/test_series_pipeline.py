"""The whole series pipeline: through the CLI services and through the REST API with the
real job runner. Fake text and image providers; the TTS fake returns real MP3 tones, so a
real MP4 is rendered from assembled dialogue with speaker subtitles."""

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import REFERENCE_VIEW_ORDER, ContentStatus, ProjectStage
from app.media.dialogue import dialogue_duration_ms, dialogue_segments
from app.media.ffmpeg import RENDER_FPS, clip_frame_count
from app.media.probe import probe_duration_ms
from app.media.subtitles import merge_srt, parse_srt
from app.providers.placeholder_tts import PlaceholderTtsProvider
from app.services import episode_service, render_service
from app.services.project_loading import get_project
from app.services.render_service import DialogueGaps
from app.storage.local import LocalStorage, tmp_dir_path
from app.workers.handlers import JobContext
from app.workers.runner import JobRunner
from scripts.run_pipeline import prepare_series_characters, run_pipeline
from tests.factories import make_series
from tests.fakes.providers import (
    FakeImageProvider,
    FakeTextProvider,
    fake_tts_providers,
)
from tests.integration.series_support import animate_through_api

SYNC_TOLERANCE_MS = 100
GAPS = DialogueGaps(same_speaker_ms=350, speaker_change_ms=550)


async def test_cli_pipeline_renders_an_episode_with_named_subtitles(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    merged: list[str] = []

    def capture_merge(parts: list[tuple[str, int]]) -> str:
        merged.append(merge_srt(parts))
        return merged[-1]

    monkeypatch.setattr(render_service, "merge_srt", capture_merge)
    series = make_series()
    db_session.add(series)
    await db_session.flush()
    image_provider = FakeImageProvider()
    # The real offline engine: silent MP3s as long as each line would take to speak.
    tts_providers = fake_tts_providers(PlaceholderTtsProvider(chars_per_second=14, min_ms=600))
    storage = LocalStorage(tmp_path)
    reports: list[str] = []

    character_ids = await prepare_series_characters(
        db_session,
        series,
        image_provider=image_provider,
        tts_providers=tts_providers,
        storage=storage,
        report=reports.append,
    )
    episode = await episode_service.create_episode(
        db_session,
        series.id,
        title="Episode 1",
        topic="Volcanoes",
        character_ids=character_ids,
        target_duration_seconds=None,
        is_subtitles_enabled=None,
        tts_providers=tts_providers,
    )
    project = await get_project(db_session, episode.id)
    video_path = await run_pipeline(
        db_session,
        project,
        text_provider=FakeTextProvider(),
        image_provider=image_provider,
        tts_providers=tts_providers,
        storage=storage,
        image_concurrency=2,
        max_scenes=3,
        burn_subtitles=True,
        gaps=GAPS,
        report=reports.append,
    )

    assert project.stage is ProjectStage.completed
    assert [character.name for character in project.cast] == ["Mira", "Bolt"]
    for character in project.cast:
        assert {design.view for design in character.current_designs} == set(REFERENCE_VIEW_ORDER)
        assert {design.status for design in character.current_designs} == {ContentStatus.approved}
    lines = [line for scene in project.scenes for line in scene.lines]
    assert len(lines) == 4 + 3 + 3
    assert all(line.current_audio.status is ContentStatus.approved for line in lines)  # type: ignore[union-attr]
    assert not (tmp_path / tmp_dir_path(project.id)).exists()
    assert len(reports) == 2 + 11

    # Per character: the main design (no reference), then three turnaround views (the main
    # design as reference); then scenes with both characters sharing 4 references.
    assert [call["character_reference_count"] for call in image_provider.calls] == [
        *([0, 1, 1, 1] * 2),
        4,
        4,
        4,
    ]
    assert not any(call["has_reference"] for call in image_provider.calls)

    # Each clip is its assembled dialogue (measured line lengths + gaps) plus padding.
    expected_ms = 0
    for scene in project.scenes:
        segments = dialogue_segments(
            [line.character_id for line in scene.lines],
            [line.current_audio.duration_ms or 0 for line in scene.lines],  # type: ignore[union-attr]
            same_speaker_gap_ms=GAPS.same_speaker_ms,
            speaker_change_gap_ms=GAPS.speaker_change_ms,
        )
        expected_ms += round(clip_frame_count(dialogue_duration_ms(segments)) * 1000 / RENDER_FPS)
    video_ms = await probe_duration_ms(video_path, stream="v:0")
    audio_ms = await probe_duration_ms(video_path, stream="a:0")
    assert abs(video_ms - audio_ms) <= SYNC_TOLERANCE_MS
    assert abs(video_ms - expected_ms) <= SYNC_TOLERANCE_MS

    # The final subtitles: the narrator line unlabelled, every other line with its speaker.
    cues = parse_srt(merged[-1])
    assert [cue.text.split(":")[0] for cue in cues[:4]] == [
        "About Volcanoes.",
        "Mira",
        "Mira",
        "Bolt",
    ]
    narrator_ms = project.scenes[0].lines[0].current_audio.duration_ms  # type: ignore[union-attr]
    assert cues[1].start_ms == (narrator_ms or 0) + GAPS.speaker_change_ms


async def _drain(runner: JobRunner) -> int:
    count = 0
    while await runner.run_next() is not None:
        count += 1
    return count


async def _ok(response: Any, status_code: int = 200) -> dict[str, Any]:
    assert response.status_code == status_code, response.text
    body: dict[str, Any] = response.json()
    return body


async def _make_ready(api: AsyncClient, runner: JobRunner, character_id: str) -> None:
    """Main design, then turnaround, each generated by the runner and approved."""
    await _ok(await api.post(f"/characters/{character_id}/designs/main/regenerate"), 202)
    assert await _drain(runner) == 1
    await _ok(await api.post(f"/characters/{character_id}/designs/main/approve"))
    turnaround = await _ok(await api.post(f"/characters/{character_id}/turnaround/generate"), 202)
    assert await _drain(runner) == len(turnaround["jobs"]) == 3
    for view in ("three_quarter", "side", "back"):
        body = await _ok(await api.post(f"/characters/{character_id}/designs/{view}/approve"))
    assert body["is_ready"] is True


async def test_series_to_approved_episode_video_through_the_api(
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
    series = await _ok(
        await api.post(
            "/series",
            json={
                "title": "Kitchen robots",
                "world_description": "A small bakery run by robots.",
                "language": "en-US",
                "aspect_ratio": "9:16",
                "voice_name": "Kore",
                "target_episode_duration_seconds": 30,
                "is_subtitles_enabled": True,
            },
        ),
        201,
    )
    ids = []
    for name in ("Ada", "Max"):
        character = await _ok(
            await api.post(
                f"/series/{series['id']}/characters",
                json={"name": name, "visual_description": f"{name}, a friendly robot."},
            ),
            201,
        )
        await _make_ready(api, runner, character["id"])
        ids.append(character["id"])
    preview = await _ok(await api.post(f"/characters/{ids[0]}/voice/preview"), 202)
    await _drain(runner)
    sample = await api.get(f"/characters/{ids[0]}/voice/previews/{preview['id']}/file")
    assert sample.status_code == 200 and sample.headers["content-type"] == "audio/mpeg"

    episode = await _ok(
        await api.post(
            f"/series/{series['id']}/episodes",
            json={"title": "Ep 1", "topic": "A robot learns to cook", "character_ids": ids},
        ),
        201,
    )
    base = f"/projects/{episode['id']}"

    # Script: dialogue for the cast.
    await _ok(await api.post(f"{base}/script/generate"), 202)
    assert await _drain(runner) == 1
    await _ok(await api.post(f"{base}/script/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "storyboard"

    # Storyboard: every scene at once, with the characters' design views.
    body = await _ok(await api.get(base))
    scenes = body["scenes"]
    images = await _ok(await api.post(f"{base}/images/generate"), 202)
    assert images["is_awaiting_reference"] is False and len(images["jobs"]) == len(scenes)
    await _drain(runner)
    for scene in scenes:
        await _ok(await api.post(f"/scenes/{scene['id']}/image/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "voiceover"

    # Voiceover: one job per line; approve scene by scene.
    line_count = sum(len(scene["lines"]) for scene in scenes)
    audio_jobs = await _ok(await api.post(f"{base}/audio/generate"), 202)
    assert len(audio_jobs["jobs"]) == line_count
    await _drain(runner)
    for scene in scenes:
        await _ok(await api.post(f"/scenes/{scene['id']}/lines/audio/approve"))
    assert (await _ok(await api.post(f"{base}/advance")))["stage"] == "animation"

    # Animation: motion prompts (mouths talking: the series default), then clips.
    await animate_through_api(api, base.removeprefix("/projects/"), lambda: _drain(runner))

    # Music: an intro and a bed made offline, approved, and made the series' defaults.
    series_base = f"/series/{series['id']}"
    for role in ("intro", "bed"):
        await _ok(
            await api.post(
                f"{series_base}/music/generate",
                json={"role": role, "title": role, "prompt": "calm", "expected_cost_usd": 0},
            ),
            202,
        )
    await _drain(runner)
    tracks = (await _ok(await api.get(f"{series_base}/music")))["tracks"]
    by_role = {track["role"]: track["id"] for track in tracks}
    for track_id in by_role.values():
        await _ok(await api.post(f"/music-tracks/{track_id}/approve"))
    await _ok(
        await api.patch(
            series_base,
            json={
                "music_intro_track_id": by_role["intro"],
                "music_bed_track_id": by_role["bed"],
            },
        )
    )

    # Render (subtitles by the series default) and approve.
    render_job = await _ok(await api.post(f"{base}/render"), 202)
    assert render_job["payload"]["burn_subtitles"] is True
    await _drain(runner)
    assert (await _ok(await api.get(f"/jobs/{render_job['id']}")))["status"] == "succeeded"
    completed = await _ok(await api.post(f"{base}/render/approve"))
    assert completed["stage"] == "completed"
    assert [(item["role"], item["track_id"]) for item in completed["current_render"]["music"]] == [
        ("intro", by_role["intro"]),
        ("bed", by_role["bed"]),
    ]
    video = await api.get(completed["current_render"]["file_url"], headers={"Range": "bytes=0-7"})
    assert video.status_code == 206 and video.content[4:8] == b"ftyp"

    # The render keeps its subtitles (burned in here) as an SRT next to it.
    srt = await api.get(completed["current_render"]["subtitle_url"])
    assert srt.status_code == 200 and "Ada: " in srt.text

    # Export: a ZIP of the completed episode, and a compilation with a title card.
    export_job = await _ok(await api.post(f"{series_base}/exports/zip"), 202)
    await _drain(runner)
    export_job = await _ok(await api.get(f"/jobs/{export_job['id']}"))
    assert export_job["status"] == "succeeded" and export_job["result"]["episode_count"] == 1
    archive = await api.get(f"{series_base}/exports/{export_job['id']}/file")
    assert archive.status_code == 200 and archive.content[:2] == b"PK"
    compilation = await _ok(
        await api.post(
            f"{series_base}/compilations",
            json={"title": "Season 1", "project_ids": [episode["id"]], "title_card_seconds": 1},
        ),
        201,
    )
    compilation_base = f"/compilations/{compilation['id']}"
    await _ok(await api.post(f"{compilation_base}/render"), 202)
    await _drain(runner)
    compiled = await _ok(await api.post(f"{compilation_base}/render/approve"))
    assert compiled["current_render"]["status"] == "approved"
    assert compiled["current_render"]["render_snapshot"] == [completed["current_render"]["id"]]
    compiled_video = await api.get(compiled["current_render"]["file_url"])
    assert compiled_video.status_code == 200 and compiled_video.content[4:8] == b"ftyp"

    image_calls = job_context.image_provider.calls  # type: ignore[attr-defined]
    scene_calls = [call for call in image_calls if call["scene_number"] is not None]
    assert [call["character_reference_count"] for call in scene_calls] == [4] * len(scenes)

    # The completed episode is frozen: a new look for Ada leaves it alone...
    look = await _ok(await api.patch(f"/characters/{ids[0]}", json={"visual_description": "Red."}))
    assert all(item.get("project_id") is None for item in look["invalidations"])
    first_line = scenes[0]["lines"][1]
    frozen = await api.patch(f"/lines/{first_line['id']}", json={"text": "Changed."})
    assert frozen.status_code == 409
    # ...until it is reopened: Ada's scenes then go back to the storyboard.
    reopened = await _ok(await api.post(f"{base}/reopen"))
    assert reopened["stage"] == "storyboard"
    assert {item["reason"] for item in reopened["invalidations"]} >= {"changed_since_completed"}
    # ...and the compilation it is in goes back to draft.
    assert {"compilation_render", "render"} <= {
        item["item_type"] for item in reopened["invalidations"]
    }
    listed = await _ok(await api.get(f"{series_base}/compilations"))
    assert listed["compilations"][0]["current_render"]["status"] == "draft"
