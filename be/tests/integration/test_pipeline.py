"""The whole pipeline through the real services, database, state machine, and ffmpeg.

Text, image, and TTS providers are fakes (no network); the TTS fake returns real MP3 tones
so a real short MP4 is rendered.
"""

import logging
from itertools import pairwise
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.project import Project
from app.media.ffmpeg import RENDER_FPS, clip_frame_count
from app.media.probe import probe_duration_ms
from app.services import render_service
from app.storage.local import LocalStorage, tmp_dir_path
from scripts.run_pipeline import run_pipeline
from tests.factories import make_project
from tests.fakes.providers import (
    FakeImageProvider,
    FakeTextProvider,
    ToneTtsProvider,
    fake_tts_providers,
)

SYNC_TOLERANCE_MS = 100


async def _run(
    db_session: AsyncSession, tmp_path: Path, *, burn_subtitles: bool
) -> tuple[Path, FakeImageProvider, list[str]]:
    project = make_project()
    db_session.add(project)
    await db_session.flush()
    image_provider = FakeImageProvider()
    reports: list[str] = []
    video_path = await run_pipeline(
        db_session,
        project,
        text_provider=FakeTextProvider(),
        image_provider=image_provider,
        tts_providers=fake_tts_providers(ToneTtsProvider()),
        storage=LocalStorage(tmp_path),
        image_concurrency=2,
        max_scenes=3,
        burn_subtitles=burn_subtitles,
        report=reports.append,
    )

    assert project.stage is ProjectStage.completed
    assert len(project.scenes) == 3
    for scene in project.scenes:
        assert scene.script_status is ContentStatus.approved
        assert scene.current_image is not None and scene.current_audio is not None
        assert scene.current_image.status is ContentStatus.approved
        assert scene.current_audio.status is ContentStatus.approved
    render = project.current_render
    assert render is not None and render.status is ContentStatus.approved
    assert not (tmp_path / tmp_dir_path(project.id)).exists()
    # Where each scene sits in the video (Shorts cut by it).
    timeline = render.scene_timeline or []
    assert [item["scene_id"] for item in timeline] == [str(scene.id) for scene in project.scenes]
    assert timeline[0]["start_ms"] == 0
    assert all(a["end_ms"] == b["start_ms"] for a, b in pairwise(timeline))
    assert len(reports) == 12
    for scene in project.scenes:
        clip = scene.current_clip
        assert clip is not None and clip.status is ContentStatus.approved
        assert scene.motion_prompt
    return video_path, image_provider, reports


async def test_pipeline_renders_an_mp4_with_audio_in_sync(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    video_path, image_provider, _ = await _run(db_session, tmp_path, burn_subtitles=True)

    assert video_path.is_file() and video_path.suffix == ".mp4"
    assert video_path.is_relative_to(tmp_path)

    # Scene 1 is generated alone, with no reference; later scenes get its approved image.
    assert [call["has_reference"] for call in image_provider.calls] == [False, True, True]
    assert [call["scene_number"] for call in image_provider.calls] == [1, 2, 3]

    # Tones are 800, 900, 1000 ms; each clip adds 300 ms of padding.
    expected_ms = sum(
        round(clip_frame_count(duration) * 1000 / RENDER_FPS) for duration in (800, 900, 1000)
    )
    video_ms = await probe_duration_ms(video_path, stream="v:0")
    audio_ms = await probe_duration_ms(video_path, stream="a:0")
    assert abs(video_ms - audio_ms) <= SYNC_TOLERANCE_MS
    assert abs(video_ms - expected_ms) <= SYNC_TOLERANCE_MS


async def test_missing_subtitles_filter_renders_without_subtitles(
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(render_service, "has_ffmpeg_filter", lambda _name: False)

    with caplog.at_level(logging.WARNING, logger=render_service.__name__):
        video_path, _, _ = await _run(db_session, tmp_path, burn_subtitles=True)

    assert video_path.is_file()
    assert "no 'subtitles' filter" in caplog.text


async def test_highlight_captions_are_burned_as_word_karaoke(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    await _run(db_session, tmp_path, burn_subtitles=False)
    project = (await db_session.scalars(select(Project))).first()
    assert project is not None
    storage = LocalStorage(tmp_path)

    output = await render_service.produce_render(
        project, storage=storage, burn_subtitles=True, caption_style="highlight"
    )
    try:
        captions = output.with_name(render_service.CAPTIONS_FILE_NAME)
        assert output.is_file()
        assert "{\\k" in captions.read_text(encoding="utf-8")
    finally:
        await render_service.cleanup_render(project, storage)
