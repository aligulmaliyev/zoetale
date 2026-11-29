"""Background music (M20) through the API and the job handlers: the library (uploads with
the rights confirmation, generated tracks with their price and the series budget),
defaults and episode picks with their invalidations, deletion rules, and a real render
with intro, looped bed, and outro."""

import array
import math
import shutil
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.config import DEFAULT_GEMINI_PRICES, get_settings
from app.db.enums import (
    ContentStatus,
    JobStatus,
    MusicMode,
    MusicRole,
    MusicSource,
    ProjectStage,
)
from app.db.models.job import Job
from app.db.models.music_track import MusicTrack
from app.db.models.series import Series
from app.errors import JobFailed
from app.media.ffmpeg import run_ffmpeg
from app.media.music import MusicBed, MusicCard, MusicMix, MusicPlan
from app.media.probe import probe_duration_ms
from app.providers.placeholder_music import PlaceholderMusicProvider
from app.services import job_service, music_service
from app.services.render_service import cleanup_render, produce_render, save_render
from app.services.spending import CostEstimator
from app.services.video_pricing import VideoPricing
from app.storage.local import LocalStorage, music_track_path
from app.workers.handlers import JobContext, handle_generate_music, handle_import_music
from tests.factories import (
    add_audio,
    add_clip,
    add_image,
    add_render,
    add_scene,
    make_completed_episode,
    make_episode,
    make_project,
)
from tests.integration.loudness_support import measure
from tests.integration.series_support import body_of, run_job, save

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

CS = ContentStatus
PRICED = CostEstimator(
    text_model=None,
    image_model=None,
    image_size="1K",
    tts_model=None,
    gemini_prices=DEFAULT_GEMINI_PRICES,
    video_pricing=VideoPricing(),
    music_model="lyria-3-clip-preview",
)


async def _mp3(seconds: int = 3, frequency: int = 330) -> bytes:
    return await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration={seconds}",
            "-codec:a",
            "libmp3lame",
            "-f",
            "mp3",
            "pipe:1",
        ],
        timeout_seconds=30,
    )


async def _upload(
    api: AsyncClient,
    series: Series,
    data: bytes,
    *,
    role: str = "bed",
    rights: bool = True,
) -> Any:
    return await api.post(
        f"/series/{series.id}/music/upload",
        files={"file": ("track.mp3", data, "audio/mpeg")},
        data={"role": role, "title": "My track", "rights_confirmed": str(rights).lower()},
    )


async def _track(
    db_session: AsyncSession,
    storage: LocalStorage,
    series: Series,
    role: MusicRole,
    *,
    status: ContentStatus = ContentStatus.approved,
    seconds: int = 3,
) -> MusicTrack:
    track = MusicTrack(
        id=uuid.uuid4(),
        series_id=series.id,
        role=role,
        title=f"{role.value} track",
        source=MusicSource.upload,
        status=status,
        mime_type="audio/mpeg",
        duration_ms=seconds * 1000,
    )
    track.file_path = music_track_path(series.id, track.id, "audio/mpeg")
    await storage.write_bytes(track.file_path, await _mp3(seconds))
    series.music_tracks.append(track)
    await db_session.flush()
    return track


async def _finish(db_session: AsyncSession, job_id: str, handler: Any, context: JobContext) -> Job:
    job = await run_job(db_session, job_id, handler, context)
    await db_session.flush()
    return job


# --- The library -------------------------------------------------------------------------


async def test_an_uploaded_track_is_checked_then_approved(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    series, episode, _, _ = make_completed_episode()
    await save(db_session, series, episode)

    job = body_of(await _upload(api_client, series, await _mp3(4)), 202)
    assert job["job_type"] == "import_music" and job["series_id"] == str(series.id)
    library = body_of(await api_client.get(f"/series/{series.id}/music"))
    (track,) = library["tracks"]
    assert (track["status"], track["source"], track["role"]) == ("generating", "upload", "bed")
    assert track["rights_confirmed_at"] is not None
    assert library["generation"] == {
        "is_available": True,
        "unavailable_reason": None,
        "unavailable_code": None,
        "model": "placeholder-music",
        "price_usd": 0.0,
    }

    await _finish(db_session, job["id"], handle_import_music, job_context)

    (track,) = body_of(await api_client.get(f"/series/{series.id}/music"))["tracks"]
    assert track["status"] == "pending_approval"
    assert abs(track["duration_ms"] - 4000) < 100
    approved = body_of(await api_client.post(f"/music-tracks/{track['id']}/approve"))
    assert approved["status"] == "approved"
    audio = await api_client.get(approved["file_url"], headers={"Range": "bytes=0-3"})
    assert audio.status_code == 206 and audio.headers["content-type"] == "audio/mpeg"


async def test_uploads_need_the_rights_and_an_audio_file(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, episode, _, _ = make_completed_episode()
    await save(db_session, series, episode)
    mp3 = await _mp3(1)

    no_rights = await _upload(api_client, series, mp3, rights=False)
    assert no_rights.status_code == 422 and "rights" in no_rights.json()["error"]["message"]
    not_audio = await _upload(api_client, series, b"\x89PNG\r\n\x1a\nnot music")
    assert not_audio.status_code == 422
    empty = await _upload(api_client, series, b"")
    assert empty.status_code == 422
    settings = get_settings().model_copy(update={"music_max_bytes": 100})
    api_client._transport.app.dependency_overrides[deps.get_app_settings] = lambda: settings  # type: ignore[attr-defined]
    too_big = await _upload(api_client, series, mp3)
    assert too_big.status_code == 413


async def test_a_file_that_does_not_play_or_is_too_long_fails_for_good(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series, episode, _, _ = make_completed_episode()
    await save(db_session, series, episode)
    fake = body_of(await _upload(api_client, series, b"ID3\x04" + b"\x00" * 64), 202)

    with pytest.raises(JobFailed, match="no playable audio"):
        await _finish(db_session, fake["id"], handle_import_music, job_context)
    job = await db_session.get(Job, uuid.UUID(fake["id"]))
    assert job is not None
    job.status = JobStatus.running  # as the runner had claimed it
    await job_service.fail_job(db_session, job, "The file has no playable audio.")
    await db_session.flush()
    long = body_of(await _upload(api_client, series, await _mp3(3)), 202)
    short_limit = JobContext(**{**job_context.__dict__, "music_max_duration_seconds": 2})
    with pytest.raises(JobFailed, match="longer than"):
        await _finish(db_session, long["id"], handle_import_music, short_limit)

    tracks = body_of(await api_client.get(f"/series/{series.id}/music"))["tracks"]
    (failed,) = [track for track in tracks if track["id"] == fake["target_id"]]
    assert (failed["status"], failed["error_message"]) == (
        "failed",
        "The file has no playable audio.",
    )


async def test_a_generated_track_is_instrumental_and_made_offline(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series, episode, _, _ = make_completed_episode()
    series.tone = "playful"
    await save(db_session, series, episode)

    job = body_of(
        await api_client.post(
            f"/series/{series.id}/music/generate",
            json={"role": "intro", "title": "Opening", "prompt": "bouncy", "expected_cost_usd": 0},
        ),
        202,
    )
    context = JobContext(**{**job_context.__dict__, "music_provider": PlaceholderMusicProvider()})
    await _finish(db_session, job["id"], handle_generate_music, context)

    (track,) = body_of(await api_client.get(f"/series/{series.id}/music"))["tracks"]
    assert (track["status"], track["source"], track["model"]) == (
        "pending_approval",
        "generated",
        "placeholder-music",
    )
    assert abs(track["duration_ms"] - 30000) < 200
    assert track["prompt_snapshot"].splitlines() == [
        music_service.ROLE_HINTS[MusicRole.intro],
        "bouncy",
        "Mood: playful.",
        music_service.INSTRUMENTAL_INSTRUCTION,
    ]


class TestPricedGeneration:
    @pytest.fixture(autouse=True)
    def priced(self, api_client: AsyncClient) -> None:
        api_client._transport.app.dependency_overrides[deps.get_cost_estimator] = (  # type: ignore[attr-defined]
            lambda: PRICED
        )

    async def _generate(self, api: AsyncClient, series: Series, expected: float) -> Any:
        return await api.post(
            f"/series/{series.id}/music/generate",
            json={"role": "bed", "title": "Bed", "prompt": "calm", "expected_cost_usd": expected},
        )

    async def test_the_price_the_user_saw_is_reserved_against_the_limit(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        series, episode, _, _ = make_completed_episode()
        series.spending_limit_usd = Decimal("0.05")
        await save(db_session, series, episode)
        assert body_of(await api_client.get(f"/series/{series.id}/music"))["generation"][
            "price_usd"
        ] == pytest.approx(0.04)

        changed = await self._generate(api_client, series, 0.0)
        assert changed.status_code == 409 and changed.json()["error"]["code"] == "cost_changed"
        job = body_of(await self._generate(api_client, series, 0.04), 202)
        assert job["estimated_cost_usd"] == pytest.approx(0.04)
        over = await self._generate(api_client, series, 0.04)  # 0.04 of 0.05 is reserved
        assert over.status_code == 409 and over.json()["error"]["code"] == "budget_exceeded"

    async def test_music_that_cannot_be_generated_says_why(
        self, api_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        series, episode, _, _ = make_completed_episode()
        await save(db_session, series, episode)
        api_client._transport.app.dependency_overrides[deps.get_music_unavailable_reason] = (  # type: ignore[attr-defined]
            lambda: "GEMINI_API_KEY is not set."
        )

        response = await self._generate(api_client, series, 0.04)

        assert response.status_code == 409
        assert "GEMINI_API_KEY is not set." in response.json()["error"]["message"]
        library = body_of(await api_client.get(f"/series/{series.id}/music"))
        assert library["generation"]["is_available"] is False


# --- Defaults, picks, and what they invalidate --------------------------------------------------


async def test_series_defaults_make_episodes_in_progress_render_again(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, completed, ada, _ = make_completed_episode()
    in_progress = make_episode(series, [ada], ProjectStage.completed)
    add_render(in_progress, CS.approved)
    silent = make_episode(series, [ada], ProjectStage.completed)
    silent.music_mode = MusicMode.off
    add_render(silent, CS.approved)
    await save(db_session, series, completed, in_progress, silent)
    in_progress.stage = ProjectStage.render
    silent.stage = ProjectStage.render
    bed = await _track(db_session, storage, series, MusicRole.bed)
    pending = await _track(db_session, storage, series, MusicRole.bed, status=CS.pending_approval)
    intro = await _track(db_session, storage, series, MusicRole.intro)

    not_approved = await api_client.patch(
        f"/series/{series.id}", json={"music_bed_track_id": str(pending.id)}
    )
    assert not_approved.status_code == 409
    wrong_role = await api_client.patch(
        f"/series/{series.id}", json={"music_bed_track_id": str(intro.id)}
    )
    assert wrong_role.status_code == 422
    changed = body_of(
        await api_client.patch(f"/series/{series.id}", json={"music_bed_track_id": str(bed.id)})
    )

    assert changed["music_bed_track_id"] == str(bed.id)
    renders = {
        (item["reason"], item["project_id"])
        for item in changed["invalidations"]
        if item["item_type"] == "render"
    }
    assert renders == {("music_changed", str(in_progress.id))}
    assert (await api_client.get(f"/projects/{completed.id}")).json()["current_render"][
        "status"
    ] == "approved"
    playing = body_of(await api_client.get(f"/projects/{in_progress.id}"))["music"]
    assert playing["music_mode"] == "series" and playing["playing_bed_track_id"] == str(bed.id)
    cleared = body_of(
        await api_client.patch(f"/series/{series.id}", json={"music_bed_track_id": None})
    )
    assert cleared["music_bed_track_id"] is None


async def test_an_episode_picks_its_own_music(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, _, ada, _ = make_completed_episode()
    episode = make_episode(series, [ada], ProjectStage.render)
    add_render(episode, CS.approved)
    other_series, other_episode, _, _ = make_completed_episode()
    await save(db_session, series, episode, other_series, other_episode)
    episode.stage = ProjectStage.completed
    await db_session.flush()
    episode.stage = ProjectStage.render
    bed = await _track(db_session, storage, series, MusicRole.bed)
    foreign = await _track(db_session, storage, other_series, MusicRole.bed)

    other = await api_client.patch(
        f"/projects/{episode.id}", json={"music_bed_track_id": str(foreign.id)}
    )
    assert other.status_code == 422
    body = body_of(
        await api_client.patch(
            f"/projects/{episode.id}",
            json={"music_mode": "custom", "music_bed_track_id": str(bed.id)},
        )
    )

    assert body["music"]["music_mode"] == "custom"
    assert body["music"]["playing_bed_track_id"] == str(bed.id)
    assert ("render", "music_changed") in {
        (item["item_type"], item["reason"]) for item in body["invalidations"]
    }
    narration = make_project()
    await save(db_session, narration)
    refused = await api_client.patch(f"/projects/{narration.id}", json={"music_mode": "series"})
    assert refused.status_code == 422
    series_track = await api_client.patch(
        f"/projects/{narration.id}",
        json={"music_mode": "custom", "music_bed_track_id": str(bed.id)},
    )
    assert series_track.status_code == 422


async def test_a_track_in_use_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, completed, _, _ = make_completed_episode()
    await save(db_session, series, completed)
    default = await _track(db_session, storage, series, MusicRole.bed)
    picked = await _track(db_session, storage, series, MusicRole.bed)
    free = await _track(db_session, storage, series, MusicRole.outro)
    series.music_bed_track_id = default.id
    completed.music_mode = MusicMode.custom
    completed.music_bed_track_id = picked.id
    await db_session.flush()

    assert (await api_client.delete(f"/music-tracks/{default.id}")).status_code == 409
    assert (await api_client.delete(f"/music-tracks/{picked.id}")).status_code == 409
    assert free.file_path is not None
    file = storage.resolve(free.file_path)
    assert (await api_client.delete(f"/music-tracks/{free.id}")).status_code == 204
    assert not file.exists()


# --- The render ------------------------------------------------------------------------------


async def test_render_music_plan_follows_the_series(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    series, episode, _, _ = make_completed_episode()
    series.title = "Qara quzu"
    series.language = "az-AZ"
    episode.title = "Meşədə"
    await save(db_session, series, episode)
    intro = await _track(db_session, storage, series, MusicRole.intro, seconds=30)
    bed = await _track(db_session, storage, series, MusicRole.bed)
    series.music_intro_track_id, series.music_bed_track_id = intro.id, bed.id

    plan = await music_service.render_music_plan(db_session, episode, mix=MusicMix())

    assert plan is not None and plan.intro is not None and plan.outro is None
    assert plan.intro.lines == ("Qara quzu", "Epizod 1: Meşədə")
    assert plan.intro.duration_ms == 15000  # at most MUSIC_INTRO_MAX_SECONDS
    assert plan.snapshot == [
        {"role": "intro", "id": str(intro.id)},
        {"role": "bed", "id": str(bed.id)},
    ]
    series.has_music_intro_outro = False
    only_bed = await music_service.render_music_plan(db_session, episode, mix=MusicMix())
    assert only_bed is not None and only_bed.intro is None and only_bed.bed is not None
    episode.music_mode = MusicMode.off
    assert await music_service.render_music_plan(db_session, episode, mix=MusicMix()) is None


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


async def test_a_render_opens_and_closes_with_music_and_loops_the_bed(
    storage: LocalStorage,
) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    for index in range(2):
        scene = add_scene(project)
        scene.id = uuid.uuid4()
        add_image(scene, CS.approved)
        audio = add_audio(scene, CS.approved)
        clip = add_clip(scene, CS.approved)
        audio.file_path = f"voice-{index}.mp3"
        path = storage.resolve(audio.file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(await _mp3(2, 800))
        audio.duration_ms = await probe_duration_ms(path)
        clip.file_path = f"clip-{index}.mp4"
        await run_ffmpeg(
            [
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=64x36:rate=24:duration=4",
                str(storage.resolve(clip.file_path)),
            ],
            timeout_seconds=30,
        )
        clip.duration_ms = 4000
    for name, seconds in (("intro.mp3", 3), ("bed.mp3", 2), ("outro.mp3", 3)):
        storage.resolve(name).write_bytes(await _mp3(seconds, 220))
    plan = MusicPlan(
        intro=MusicCard(track_id="i", path="intro.mp3", duration_ms=2000, lines=("Show",)),
        bed=MusicBed(track_id="b", path="bed.mp3", track_duration_ms=2000),
        outro=MusicCard(track_id="o", path="outro.mp3", duration_ms=2000, lines=("Show",)),
        mix=MusicMix(loop_crossfade_ms=500, fade_ms=200),
    )

    output = await produce_render(project, storage=storage, burn_subtitles=False, music=plan)
    try:
        duration_ms = await probe_duration_ms(output)
        # Scene 2's 300 ms padding: no speech there, only the bed (looped past its 2 s).
        between = _rms_db(await _pcm(output, 2.0 + 4.6 + 0.05, 0.15))
        loudness = await measure(output)
        render = add_render(project, CS.generating, version=1)
        await save_render(project, render, output, storage, plan)
    finally:
        await cleanup_render(project, storage)

    # Intro 2 s + two 2.3 s scenes + outro 2 s.
    assert abs(duration_ms - 8600) < 150
    assert between > -45
    assert abs(loudness.integrated_lufs - -16) <= 1.0
    assert render.music_snapshot == plan.snapshot


# --- A narration project's own music --------------------------------------------------------------


async def test_a_narration_project_has_its_own_library_and_picks(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project = make_project()
    await save(db_session, project)

    job = body_of(
        await api_client.post(
            f"/projects/{project.id}/music/upload",
            files={"file": ("bed.mp3", await _mp3(3), "audio/mpeg")},
            data={"role": "bed", "title": "Calm bed", "rights_confirmed": "true"},
        ),
        202,
    )
    assert job["project_id"] == str(project.id) and job["series_id"] is None
    await _finish(db_session, job["id"], handle_import_music, job_context)
    library = body_of(await api_client.get(f"/projects/{project.id}/music"))
    (track,) = library["tracks"]
    assert (track["project_id"], track["series_id"]) == (str(project.id), None)
    assert track["status"] == "pending_approval"
    stored = await db_session.get(MusicTrack, uuid.UUID(track["id"]))
    assert stored is not None and stored.file_path is not None
    assert f"projects/{project.id}/music/" in stored.file_path
    body_of(await api_client.post(f"/music-tracks/{track['id']}/approve"))

    picked = body_of(
        await api_client.patch(
            f"/projects/{project.id}",
            json={"music_mode": "custom", "music_bed_track_id": track["id"]},
        )
    )
    assert picked["music"]["playing_bed_track_id"] == track["id"]
    in_use = await api_client.delete(f"/music-tracks/{track['id']}")
    assert in_use.status_code == 409


async def test_an_episode_has_no_library_of_its_own(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, episode, _, _ = make_completed_episode()
    await save(db_session, series, episode)

    assert (await api_client.get(f"/projects/{episode.id}/music")).status_code == 422


async def test_a_narration_render_plays_its_own_music_with_its_title_on_the_cards(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = make_project()
    project.title = "Why the sea is salty"
    await save(db_session, project)
    intro = MusicTrack(
        id=uuid.uuid4(),
        project_id=project.id,
        role=MusicRole.intro,
        title="Intro",
        source=MusicSource.upload,
        status=ContentStatus.approved,
        mime_type="audio/mpeg",
        duration_ms=5000,
    )
    intro.file_path = music_track_path(None, intro.id, "audio/mpeg", project_id=project.id)
    await storage.write_bytes(intro.file_path, await _mp3(5))
    project.music_tracks.append(intro)
    await db_session.flush()
    project.music_mode = MusicMode.custom
    project.music_intro_track_id = intro.id

    plan = await music_service.render_music_plan(db_session, project, mix=MusicMix())

    assert plan is not None and plan.intro is not None and plan.bed is None
    assert plan.intro.lines == ("Why the sea is salty",)
    assert plan.background_path is None
    project.music_mode = MusicMode.off
    assert await music_service.render_music_plan(db_session, project, mix=MusicMix()) is None
