"""M49 (G): media in R2, against a fake bucket served over real HTTP (`tests/fakes/s3_http.py`),
so ffmpeg reads the presigned URLs as it reads R2's.

The high-risk rules: nothing is ever overwritten (`If-None-Match: *`; a lost answer of our
own write still counts as written), a delete never leaves its folder's prefix, a version is
not finished before its file is uploaded, work dirs are separate per job and removed on
success and on failure, and presigned URLs never reach a log line or an error message. One
full pipeline runs with every file in the fake bucket.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.asset import VideoClipAsset
from app.errors import FfmpegError, StorageError
from app.logging_config import JsonFormatter, log_context
from app.media.ffmpeg import run_ffmpeg
from app.media.probe import probe_duration_ms
from app.services.project_loading import get_project
from app.storage.local import JOBS_DIR, LocalStorage
from app.storage.r2 import MEDIA_PREFIX, R2MediaStorage, media_key, media_prefix
from scripts.run_pipeline import run_pipeline
from tests.factories import make_project
from tests.fakes.providers import (
    FakeImageProvider,
    FakeTextProvider,
    ToneTtsProvider,
    fake_tts_providers,
)
from tests.fakes.s3_http import RunningBucket, fake_s3_server, r2_media_storage
from tests.integration.test_clip_repair import _episode


@pytest.fixture
def bucket() -> Iterator[RunningBucket]:
    with fake_s3_server() as running:
        yield running


@pytest.fixture
async def r2(bucket: RunningBucket, tmp_path: Path) -> AsyncIterator[R2MediaStorage]:
    async with httpx.AsyncClient() as client:
        yield r2_media_storage(bucket, tmp_path / "storage", http_client=client)


def _workspaces(storage: LocalStorage) -> list[str]:
    root = storage.root / JOBS_DIR
    return sorted(path.name for path in root.iterdir()) if root.is_dir() else []


# --- Keys ------------------------------------------------------------------------------------


def test_keys_are_the_stored_paths_under_media() -> None:
    assert media_key("projects/a/v1.mp4") == "media/projects/a/v1.mp4"
    assert media_prefix("projects/ab") == "media/projects/ab/"
    assert media_prefix("projects/ab/") == "media/projects/ab/"
    for bad in ("", "/etc/passwd", "projects/../users", "projects//a", "./a", "a\\b"):
        with pytest.raises(StorageError):
            media_key(bad)


# --- Never overwritten -----------------------------------------------------------------------


async def test_a_write_never_replaces_an_object(r2: R2MediaStorage, bucket: RunningBucket) -> None:
    await r2.write_bytes("projects/p/images/s/v1.png", b"first")
    with pytest.raises(StorageError, match="never overwritten"):
        await r2.write_bytes("projects/p/images/s/v1.png", b"second")
    assert bucket.bucket.objects["media/projects/p/images/s/v1.png"].data == b"first"


async def test_a_lost_answer_of_our_own_write_counts_as_written(
    r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    # The first PUT is stored but its answer never arrives; the retry finds our bytes.
    bucket.bucket.lose_put_answers = 1
    await r2.write_bytes("projects/p/audio/s/v1.mp3", b"speech")
    assert bucket.bucket.objects["media/projects/p/audio/s/v1.mp3"].data == b"speech"
    # Someone else's bytes under the key are never taken for ours.
    bucket.bucket.put("media/projects/p/audio/s/v2.mp3", b"other")
    with pytest.raises(StorageError):
        await r2.write_bytes("projects/p/audio/s/v2.mp3", b"speech")


async def test_a_shared_file_is_a_copy_and_never_replaces_one(
    r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    await r2.write_bytes("projects/a/images/s/v1.png", b"image")
    await r2.share_file("projects/a/images/s/v1.png", "projects/b/images/t/v1.png")
    assert bucket.bucket.objects["media/projects/b/images/t/v1.png"].data == b"image"
    await r2.write_bytes("projects/c/images/u/v1.png", b"theirs")
    with pytest.raises(StorageError):
        await r2.share_file("projects/a/images/s/v1.png", "projects/c/images/u/v1.png")
    assert bucket.bucket.objects["media/projects/c/images/u/v1.png"].data == b"theirs"


async def test_an_upload_is_published_only_once_it_succeeded(
    r2: R2MediaStorage, bucket: RunningBucket, tmp_path: Path
) -> None:
    source = tmp_path / "render.mp4"
    source.write_bytes(b"video bytes")
    bucket.bucket.fail_puts = 10
    with pytest.raises(StorageError):
        await r2.move_into_place(source, "projects/p/renders/v1.mp4")
    assert "media/projects/p/renders/v1.mp4" not in bucket.bucket.objects
    # The local file stays for a retry; it goes only once the object is there.
    assert source.is_file()
    bucket.bucket.fail_puts = 0
    await r2.move_into_place(source, "projects/p/renders/v1.mp4")
    assert bucket.bucket.objects["media/projects/p/renders/v1.mp4"].data == b"video bytes"
    assert not source.exists()


# --- Deletes stay inside their prefix --------------------------------------------------------


async def test_a_folder_delete_never_leaves_its_prefix(
    r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    for key in (
        "media/projects/ab/images/s/v1.png",
        "media/projects/ab/renders/v1.mp4",
        "media/projects/abc/images/s/v1.png",
        "media/projects/ab.txt",
        "runpod/token/clip.mp4",
        "projects/ab/not-media.png",
    ):
        bucket.bucket.put(key, b"x")

    await r2.remove_dir("projects/ab")

    assert bucket.bucket.key_list() == [
        "media/projects/ab.txt",
        "media/projects/abc/images/s/v1.png",
        "projects/ab/not-media.png",
        "runpod/token/clip.mp4",
    ]
    deleted = [key for method, key in bucket.bucket.requests if method == "DELETE"]
    assert sorted(deleted) == [
        "media/projects/ab/images/s/v1.png",
        "media/projects/ab/renders/v1.mp4",
    ]


async def test_sizes_come_from_the_listing(r2: R2MediaStorage, bucket: RunningBucket) -> None:
    bucket.bucket.put("media/projects/a/images/s/v1.png", b"12345")
    bucket.bucket.put("media/projects/a/renders/v1.mp4", b"1234567890")
    bucket.bucket.put("media/projects/ab/renders/v1.mp4", b"1")
    assert await r2.total_bytes(["projects/a"]) == 15
    seen: set[object] = set()
    assert await r2.freed_bytes(["projects/a"], seen) == 15
    assert await r2.freed_bytes(["projects/a/renders/v1.mp4"], seen) == 0  # counted once


# --- Serving ---------------------------------------------------------------------------------


async def test_a_file_is_served_as_a_short_lived_redirect(
    r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    await r2.write_bytes("projects/p/renders/v1.mp4", b"video")
    response = r2.file_response(
        "projects/p/renders/v1.mp4", media_type="video/mp4", filename="Qara quzu.mp4"
    )
    assert response.status_code == 302
    assert response.headers["cache-control"] == "private, max-age=300"
    location = response.headers["location"]
    assert location.startswith(f"{bucket.endpoint}/{bucket.bucket.name}/media/projects/p/")
    assert "X-Amz-Signature=" in location
    assert "response-content-disposition=" in location
    # Within one signing window the URL stays the same (the browser cache keeps working).
    again = r2.file_response(
        "projects/p/renders/v1.mp4", media_type="video/mp4", filename="Qara quzu.mp4"
    )
    assert again.headers["location"] == location

    async with httpx.AsyncClient() as client:
        fetched = await client.get(location, headers={"Range": "bytes=1-3"})
    assert fetched.status_code == 206 and fetched.content == b"ide"
    assert fetched.headers["content-disposition"].startswith("attachment; filename*=utf-8''")


# --- Work dirs -------------------------------------------------------------------------------


async def test_work_dirs_are_per_job_and_removed_on_success_and_failure(
    r2: R2MediaStorage,
) -> None:
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    with log_context(job_id=first):
        async with r2.job_workspace() as work_first:
            with log_context(job_id=second):
                async with r2.job_workspace() as work_second:
                    assert work_first != work_second
                    assert sorted(_workspaces(r2)) == sorted([first, second])
            # Nested blocks of one job share its dir; it stays until the outer one ends.
            async with r2.job_workspace() as nested:
                assert nested == work_first
            assert work_first.is_dir()
    assert _workspaces(r2) == []

    with log_context(job_id=first), pytest.raises(RuntimeError):
        async with r2.job_workspace() as work:
            (work / "partial.mp4").write_bytes(b"half")
            raise RuntimeError("ffmpeg died")
    assert _workspaces(r2) == []


async def test_ffmpeg_reads_inputs_from_presigned_urls_and_never_logs_them(
    r2: R2MediaStorage, bucket: RunningBucket, caplog: pytest.LogCaptureFixture
) -> None:
    await r2.write_bytes("projects/p/audio/s/v1.wav", _silent_wav(800))
    url = r2.media_input("projects/p/audio/s/v1.wav")
    assert isinstance(url, str) and "X-Amz-Signature=" in url
    assert 700 <= await probe_duration_ms(url) <= 900

    # A missing object: ffmpeg's error names the file, never the signed query.
    missing = r2.media_input("projects/p/audio/s/v9.wav")
    with caplog.at_level(logging.WARNING), pytest.raises(FfmpegError) as raised:
        await run_ffmpeg(
            ["-hide_banner", "-i", str(missing), "-f", "null", "-"], timeout_seconds=30
        )
    error = raised.value
    text = f"{error.message} {error.details}"
    assert "X-Amz-Signature" not in text and "X-Amz-Credential" not in text
    logging.getLogger("tests.r2").warning("ffmpeg failed: %s (input %s)", error.message, missing)
    for record in caplog.records:
        line = JsonFormatter().format(record)
        assert "X-Amz-Signature" not in line and "X-Amz-Credential" not in line
    assert "?[SIGNED]" in JsonFormatter().format(caplog.records[-1])


# --- A version is finished only after its upload ---------------------------------------------


async def test_a_clip_whose_upload_fails_is_not_finished(
    db_session: AsyncSession, r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    from app.services.clip_repair import queue_clean_part
    from app.workers.trim_clip_handler import run_trim_clip_job
    from tests.fakes.providers import tiny_mp4

    episode, clip = await _episode(db_session, r2, await tiny_mp4(6.0))
    # The check found someone walking in at 5 s: the clean part covers the 5.3 s scene.
    clip.review = {"issues": [], "clean_ms": 5000, "can_use_clean_part": True}
    await db_session.flush()
    locked = await get_project(db_session, episode.id, for_update=True)
    job = await queue_clean_part(db_session, locked, locked.scenes[0], clip, max_slowdown=1.15)
    assert job.target_id is not None
    before = set(bucket.bucket.key_list())

    bucket.bucket.fail_puts = 100
    with log_context(job_id=str(job.id)), pytest.raises(StorageError):
        await run_trim_clip_job(
            db_session, job.target_id, source_clip_id=clip.id, trim_ms=5000, storage=r2
        )
    trimmed = await db_session.get(VideoClipAsset, job.target_id, populate_existing=True)
    assert trimmed is not None
    assert trimmed.status is ContentStatus.generating and trimmed.file_path is None
    assert set(bucket.bucket.key_list()) == before
    assert _workspaces(r2) == []

    # The rerun (the runner's retry) reads the source from its URL and publishes the cut.
    bucket.bucket.fail_puts = 0
    with log_context(job_id=str(job.id)):
        await run_trim_clip_job(
            db_session, job.target_id, source_clip_id=clip.id, trim_ms=5000, storage=r2
        )
    trimmed = await db_session.get(VideoClipAsset, job.target_id, populate_existing=True)
    assert trimmed is not None and trimmed.status is ContentStatus.pending_approval
    assert trimmed.file_path is not None
    assert media_key(trimmed.file_path) in bucket.bucket.objects
    assert _workspaces(r2) == []


# --- One full pipeline -----------------------------------------------------------------------


async def test_the_whole_pipeline_runs_with_every_file_in_the_bucket(
    db_session: AsyncSession, r2: R2MediaStorage, bucket: RunningBucket
) -> None:
    project = make_project()
    db_session.add(project)
    await db_session.flush()
    await run_pipeline(
        db_session,
        project,
        text_provider=FakeTextProvider(),
        image_provider=FakeImageProvider(),
        tts_providers=fake_tts_providers(ToneTtsProvider()),
        storage=r2,
        image_concurrency=2,
        max_scenes=3,
        burn_subtitles=True,
        report=lambda _line: None,
    )

    assert project.stage is ProjectStage.completed
    render = project.current_render
    assert render is not None and render.file_path is not None
    assert media_key(render.file_path) in bucket.bucket.objects
    for scene in project.scenes:
        for asset in (scene.current_image, scene.current_audio, scene.current_clip):
            assert asset is not None and asset.file_path is not None
            assert media_key(asset.file_path) in bucket.bucket.objects
    # Nothing published on the server's disk: only (empty) scratch space.
    published = [
        path
        for path in r2.root.rglob("*")
        if path.is_file() and not path.is_relative_to(r2.root / JOBS_DIR)
    ]
    assert published == []
    assert _workspaces(r2) == []
    # Every key is under media/.
    assert all(key.startswith(MEDIA_PREFIX) for key in bucket.bucket.key_list())
    duration_ms = await probe_duration_ms(r2.media_input(render.file_path))
    assert render.duration_ms is not None and abs(duration_ms - render.duration_ms) <= 100


def _silent_wav(duration_ms: int, rate: int = 16000) -> bytes:
    import struct

    frames = rate * duration_ms // 1000
    data = b"\x00\x00" * frames
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        len(data),
    )
    return header + data
