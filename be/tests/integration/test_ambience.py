"""Clip ambience (M19): a clip keeps its generated sound apart, a scene keeps or drops it,
the render mixes it under the speech on the shared gain curve, and older clips can get it
back from their downloaded segments (free)."""

import array
import math
import shutil
import uuid
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import AmbientMode, ContentStatus, ProjectStage, VideoProviderName
from app.db.models.project import Project
from app.errors import JobFailed
from app.media.ambience import AmbienceMix, ambience_gain_db, ambience_volume_expression
from app.media.ffmpeg import build_scene_from_clip_arguments, run_ffmpeg
from app.media.probe import probe_duration_ms, probe_has_audio
from app.services.render_service import cleanup_render, produce_render
from app.storage.local import LocalStorage
from app.workers.handlers import JobContext, handle_restore_ambience
from tests.factories import add_audio, add_clip, add_image, add_render, add_scene, make_project
from tests.fakes.providers import FakeVideoProvider, tiny_mp4
from tests.integration.series_support import body_of, run_job
from tests.integration.test_clip_generation import animated_project, clip_of, queue, run

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

CS = ContentStatus
MIX = AmbienceMix()
SAMPLE_RATE_HZ = 48000


async def _ffmpeg_to(path: Path, arguments: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        ["-hide_banner", "-loglevel", "error", "-y", *arguments, str(path)], timeout_seconds=60
    )
    return path


async def _clip_with_sound(seconds: float = 1.0) -> bytes:
    """A clip with its own sound track (as Veo returned them, or an upload)."""
    return await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=64x36:rate=24:duration={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=300:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            "-movflags",
            "frag_keyframe+empty_moov",
            "-f",
            "mp4",
            "pipe:1",
        ],
        timeout_seconds=30,
    )


async def _pcm(path: Path, start_s: float, seconds: float) -> array.array[int]:
    raw = await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            str(start_s),
            "-i",
            str(path),
            "-t",
            str(seconds),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE_HZ),
            "-f",
            "s16le",
            "pipe:1",
        ],
        timeout_seconds=30,
    )
    samples = array.array("h")
    samples.frombytes(raw)
    return samples


def _rms_db(samples: array.array[int]) -> float:
    mean_square = sum(sample * sample for sample in samples) / max(len(samples), 1)
    return 20 * math.log10(max(math.sqrt(mean_square), 1e-9) / 32768)


# --- The mix on the shared curve ------------------------------------------------------------


async def test_the_scene_mix_follows_the_gain_curve(tmp_path: Path) -> None:
    ambience = await _ffmpeg_to(
        tmp_path / "ambience.m4a",
        ["-f", "lavfi", "-i", "sine=frequency=300:duration=4", "-ac", "2", "-c:a", "aac"],
    )
    silent_voice = await _ffmpeg_to(
        tmp_path / "voice.wav", ["-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "3"]
    )
    clip = await _ffmpeg_to(
        tmp_path / "clip.mp4", ["-f", "lavfi", "-i", "testsrc=size=64x36:rate=24:duration=4"]
    )
    intervals = [(1000, 2000)]
    output = tmp_path / "scene.mkv"
    await run_ffmpeg(
        build_scene_from_clip_arguments(
            clip_path=clip,
            clip_duration_ms=4000,
            audio_path=silent_voice,
            output_path=output,
            audio_duration_ms=3000,
            width_px=64,
            height_px=36,
            ambience_path=ambience,
            ambience_volume=ambience_volume_expression(intervals, MIX),
        ),
        timeout_seconds=60,
    )

    source_db = _rms_db(await _pcm(ambience, 0.5, 2.5))
    # Windows well inside the flat parts of the curve: before, during, and after speech.
    for start_s, seconds, time_ms in ((0.2, 0.5, 450), (1.3, 0.4, 1500), (2.4, 0.6, 2700)):
        measured = _rms_db(await _pcm(output, start_s, seconds)) - source_db
        assert measured == pytest.approx(ambience_gain_db(time_ms, intervals, MIX), abs=0.6)


# --- Clips keep their sound apart -----------------------------------------------------------


async def test_a_new_clip_keeps_its_generated_sound_as_its_ambience(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    provider = FakeVideoProvider(video=await _clip_with_sound())
    project = await animated_project(db_session, storage, audio_ms=5000)
    job = await queue(db_session, project, provider, "0.30")

    await run(db_session, job, provider, storage)

    clip = await clip_of(db_session, job)
    assert clip.status is CS.pending_approval
    assert clip.file_path is not None and clip.ambience_path is not None
    assert clip.ambience_path.endswith("/v1.ambience.m4a")
    assert not await probe_has_audio(storage.resolve(clip.file_path))
    assert await probe_has_audio(storage.resolve(clip.ambience_path))
    video_ms = await probe_duration_ms(storage.resolve(clip.file_path), stream="v:0")
    ambience_ms = await probe_duration_ms(storage.resolve(clip.ambience_path))
    assert abs(ambience_ms - video_ms) < 100
    (request,) = provider.starts
    assert "Audio:" not in request.prompt


async def test_a_clip_generated_without_sound_has_no_ambience(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    provider = FakeVideoProvider(video=await tiny_mp4())
    project = await animated_project(db_session, storage, audio_ms=3000)
    job = await queue(db_session, project, provider, "0.20")

    await run(db_session, job, provider, storage)

    clip = await clip_of(db_session, job)
    assert clip.status is CS.pending_approval and clip.ambience_path is None


# --- Restore (clips made before M19) ---------------------------------------------------------


async def _old_clip(
    db_session: AsyncSession, storage: LocalStorage, *, video: bytes
) -> tuple[Project, Any]:
    """A Veo clip whose ambience was dropped (as before M19), approved, with the project
    rendered and approved; the scene keeps its ambience."""
    provider = FakeVideoProvider(video=video)
    project = await animated_project(db_session, storage, audio_ms=3000)
    project.ambient_mode = AmbientMode.keep
    job = await queue(db_session, project, provider, "0.20")
    await run(db_session, job, provider, storage)
    clip = await clip_of(db_session, job)
    if clip.ambience_path is not None:
        await storage.remove_file(clip.ambience_path)
    clip.ambience_path = None
    clip.provider = VideoProviderName.gemini
    clip.status = CS.approved
    add_render(project, CS.approved)
    project.stage = ProjectStage.completed
    await db_session.flush()
    return project, clip


async def test_restore_ambience_from_the_downloaded_segments(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project, clip = await _old_clip(db_session, storage, video=await _clip_with_sound())
    base = f"/scenes/{clip.scene_id}/clips/{clip.id}/ambience/restore"
    listed = body_of(await api_client.get(f"/projects/{project.id}"))
    assert listed["scenes"][0]["current_clip"]["ambience_url"] is None

    job = body_of(await api_client.post(base), 202)
    assert job["job_type"] == "restore_ambience" and job["target_id"] == str(clip.id)
    assert (await api_client.post(base)).status_code == 409  # already being restored
    await run_job(db_session, job["id"], handle_restore_ambience, job_context)
    await db_session.flush()

    body = body_of(await api_client.get(f"/projects/{project.id}"))
    restored = body["scenes"][0]["current_clip"]
    assert restored["ambience_url"] == f"/assets/clips/{clip.id}/file?v=1&kind=ambience"
    assert restored["can_restore_ambience"] is False
    # The render no longer matches what the scene plays: back to draft.
    assert body["current_render"]["status"] == "draft"
    assert body["stage"] == "render"
    sound = await api_client.get(restored["ambience_url"])
    assert sound.status_code == 200 and sound.headers["content-type"] == "audio/mp4"


async def test_restore_fails_for_good_when_the_segments_have_no_sound(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    _, clip = await _old_clip(db_session, storage, video=await tiny_mp4())
    job = body_of(
        await api_client.post(f"/scenes/{clip.scene_id}/clips/{clip.id}/ambience/restore"), 202
    )

    with pytest.raises(JobFailed, match="no sound"):
        await run_job(db_session, job["id"], handle_restore_ambience, job_context)


async def test_restore_needs_a_clip_without_ambience_and_its_segments(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    provider = FakeVideoProvider(video=await _clip_with_sound())
    project = await animated_project(db_session, storage, audio_ms=3000)
    job = await queue(db_session, project, provider, "0.20")
    await run(db_session, job, provider, storage)
    clip = await clip_of(db_session, job)
    clip_project_id = project.id
    base = f"/scenes/{clip.scene_id}/clips/{clip.id}/ambience/restore"

    has_one = await api_client.post(base)
    assert has_one.status_code == 409 and "already has" in has_one.json()["error"]["message"]

    # A Wan clip without a sound: nothing in its segments, nothing offered.
    clip.ambience_path = None
    await db_session.flush()
    listed = body_of(await api_client.get(f"/projects/{clip_project_id}"))
    assert listed["scenes"][0]["current_clip"]["can_restore_ambience"] is False
    not_veo = await api_client.post(base)
    assert not_veo.status_code == 409
    assert "Only clips made with Veo" in not_veo.json()["error"]["message"]

    clip.provider = VideoProviderName.gemini
    await db_session.flush()
    listed = body_of(await api_client.get(f"/projects/{clip_project_id}"))
    assert listed["scenes"][0]["current_clip"]["can_restore_ambience"] is True
    for operation_file in (storage.root / "projects").rglob("segment-*.mp4"):
        operation_file.unlink()
    gone = await api_client.post(base)
    assert gone.status_code == 409 and "segments are gone" in gone.json()["error"]["message"]
    other_scene = await api_client.post(f"/scenes/{uuid.uuid4()}/clips/{clip.id}/ambience/restore")
    assert other_scene.status_code == 404


# --- Keep / drop ------------------------------------------------------------------------------


async def _rendered_scene_with_ambience(db_session: AsyncSession) -> Project:
    project = make_project(ProjectStage.completed)
    scene = add_scene(project)
    add_image(scene, CS.approved)
    add_audio(scene, CS.approved).duration_ms = 3000
    add_clip(scene, CS.approved).ambience_path = "clip.ambience.m4a"
    add_render(project, CS.approved)
    db_session.add(project)
    await db_session.flush()
    return project


async def test_keeping_or_dropping_the_ambience_makes_the_render_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _rendered_scene_with_ambience(db_session)
    scene_id = project.scenes[0].id
    assert project.ambient_mode is AmbientMode.drop  # narration projects drop by default

    kept = body_of(await api_client.patch(f"/scenes/{scene_id}", json={"ambient_mode": "keep"}))

    assert kept["scene"]["ambient_mode"] == "keep"
    assert {(item["item_type"], item["reason"]) for item in kept["invalidations"]} == {
        ("render", "ambience_changed"),
        ("project_stage", "upstream_incomplete"),
    }
    # Following the default (drop) again changes what is heard: nothing to invalidate now
    # (the render is already draft), and the choice is cleared.
    default = body_of(await api_client.patch(f"/scenes/{scene_id}", json={"ambient_mode": None}))
    assert default["scene"]["ambient_mode"] is None and default["invalidations"] == []
    # Another field alone leaves the choice alone.
    edited = body_of(await api_client.patch(f"/scenes/{scene_id}", json={"motion_prompt": "x"}))
    assert edited["scene"]["ambient_mode"] is None


async def test_a_scene_whose_clip_has_no_ambience_invalidates_nothing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _rendered_scene_with_ambience(db_session)
    clip = project.scenes[0].current_clip
    assert clip is not None
    clip.ambience_path = None
    await db_session.flush()

    body = body_of(
        await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"ambient_mode": "keep"})
    )

    assert body["invalidations"] == []


async def test_the_ambient_mode_cannot_change_while_rendering(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _rendered_scene_with_ambience(db_session)
    assert project.current_render is not None
    project.current_render.status = CS.generating
    await db_session.flush()

    response = await api_client.patch(
        f"/scenes/{project.scenes[0].id}", json={"ambient_mode": "keep"}
    )

    assert response.status_code == 409


async def test_default_ambient_modes_apply_to_later_renders(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = await _rendered_scene_with_ambience(db_session)

    changed = body_of(
        await api_client.patch(f"/projects/{project.id}", json={"ambient_mode": "keep"})
    )

    assert changed["ambient_mode"] == "keep" and changed["invalidations"] == []
    assert changed["current_render"]["status"] == "approved"
    mix = body_of(await api_client.get("/audio-mix"))
    assert mix == {"ambient_level_db": -18.0, "ambient_duck_db": -10.0, "ambient_duck_ramp_ms": 150}


# --- The render ----------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", [AmbientMode.keep, AmbientMode.drop])
async def test_the_render_plays_kept_ambience_only(
    storage: LocalStorage, mode: AmbientMode
) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    scene = add_scene(project)
    scene.id = uuid.uuid4()
    scene.ambient_mode = mode
    add_image(scene, CS.approved)
    audio = add_audio(scene, CS.approved)
    clip = add_clip(scene, CS.approved)
    audio.file_path = "voice.wav"
    voice = await _ffmpeg_to(
        storage.resolve(audio.file_path),
        ["-f", "lavfi", "-i", "sine=frequency=800:duration=2", "-ac", "1"],
    )
    audio.duration_ms = await probe_duration_ms(voice)
    clip.file_path = "clip.mp4"
    await _ffmpeg_to(
        storage.resolve(clip.file_path),
        ["-f", "lavfi", "-i", "testsrc=size=64x36:rate=24:duration=4"],
    )
    clip.duration_ms = 4000
    clip.ambience_path = "clip.ambience.m4a"
    await _ffmpeg_to(
        storage.resolve(clip.ambience_path),
        ["-f", "lavfi", "-i", "sine=frequency=200:duration=4", "-ac", "2", "-c:a", "aac"],
    )

    output = await produce_render(project, storage=storage, burn_subtitles=False)
    try:
        # The 300 ms after the voiceover: only the ambience could sound there.
        padding = _rms_db(await _pcm(output, 2.1, 0.15))
    finally:
        await cleanup_render(project, storage)

    if mode is AmbientMode.keep:
        assert padding > -50
    else:
        assert padding < -70
