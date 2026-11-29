"""Own media: the user's image or video instead of a generated one."""

import asyncio
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.db.models.asset import ImageAsset
from app.errors import JobFailed
from app.media.ffmpeg import run_ffmpeg
from app.storage.local import LocalStorage, clip_path
from app.workers.handlers import JobContext, handle_import_clip
from tests.factories import add_audio, add_image, add_scene, make_project
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, run_job
from tests.integration.test_api_animation import _animation_project

CS = ContentStatus


async def test_an_uploaded_image_becomes_a_version_waiting_for_review(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project, script_status=CS.approved)
    add_image(scene, CS.approved)
    db_session.add(project)
    await db_session.flush()

    body = body_of(
        await api_client.post(
            f"/scenes/{scene.id}/image/upload",
            data={"likeness_consent": "true"},
            files={"file": ("photo.png", tiny_png(), "image/png")},
        )
    )

    image = body["current_image"]
    assert (image["version"], image["status"]) == (2, "pending_approval")
    uploaded = await db_session.get(ImageAsset, image["id"], populate_existing=True)
    assert uploaded is not None and uploaded.likeness_consent_at is not None
    served = await api_client.get(image["file_url"])
    assert served.status_code == 200 and served.content == tiny_png()
    versions = body_of(await api_client.get(f"/scenes/{scene.id}/images"))["images"]
    assert [item["status"] for item in versions] == ["pending_approval", "draft"]
    not_an_image = await api_client.post(
        f"/scenes/{scene.id}/image/upload",
        data={"likeness_consent": "true"},
        files={"file": ("x.png", b"text", "image/png")},
    )
    assert not_an_image.status_code == 422


async def test_an_image_without_the_likeness_consent_is_refused_and_nothing_is_stored(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    """M52: an uploaded image may show a person (and its clip can move their lips), so every
    upload needs the consent that every person in it agreed."""
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project, script_status=CS.approved)
    add_image(scene, CS.approved)
    db_session.add(project)
    await db_session.flush()
    files_before = sorted(path for path in storage.root.rglob("*") if path.is_file())

    for consent in ({"likeness_consent": "false"}, {}):
        refused = await api_client.post(
            f"/scenes/{scene.id}/image/upload",
            data=consent,
            files={"file": ("photo.png", tiny_png(), "image/png")},
        )

        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["details"]["reason"] == "likeness_consent_required"
    versions = list(
        await db_session.scalars(select(ImageAsset).where(ImageAsset.scene_id == scene.id))
    )
    assert [(item.version, item.status) for item in versions] == [(1, CS.approved)]
    assert sorted(path for path in storage.root.rglob("*") if path.is_file()) == files_before


async def _video(output: Path, seconds: int, *, with_sound: bool = True) -> bytes:
    sound = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"] if with_sound else []
    await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=320x240:rate=24:duration={seconds}",
            *sound,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            *(["-c:a", "aac", "-shortest"] if with_sound else []),
            str(output),
        ],
        timeout_seconds=60,
    )
    return await asyncio.to_thread(output.read_bytes)


async def test_an_uploaded_video_is_converted_into_the_clip_with_its_sound(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tmp_path: Path,
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[4500])
    scene = project.scenes[0]
    video = await _video(tmp_path / "product.mp4", 6)

    job = body_of(
        await api_client.post(
            f"/scenes/{scene.id}/clip/upload",
            files={"file": ("product.mp4", video, "video/mp4")},
        ),
        202,
    )
    assert job["job_type"] == "import_clip"
    await run_job(db_session, job["id"], handle_import_clip, job_context)

    clip = body_of(await api_client.get(f"/scenes/{scene.id}/clips"))["clips"][0]
    assert (clip["provider"], clip["status"], clip["segment_seconds"]) == (
        "upload",
        "pending_approval",
        [6],
    )
    assert 5900 <= clip["duration_ms"] <= 6100
    assert storage.resolve(clip_path(project.id, scene.id, 1)).is_file()
    assert clip["ambience_url"] is not None


async def test_a_video_too_short_for_the_scene_fails_with_the_reason(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    tmp_path: Path,
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[9000])
    scene = project.scenes[0]
    video = await _video(tmp_path / "short.mp4", 2, with_sound=False)
    job = body_of(
        await api_client.post(
            f"/scenes/{scene.id}/clip/upload", files={"file": ("short.mp4", video, "video/mp4")}
        ),
        202,
    )

    with pytest.raises(JobFailed, match="needs at least 9 s"):
        await run_job(db_session, job["id"], handle_import_clip, job_context)


async def test_a_clip_upload_needs_approved_audio(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.animation)
    scene = add_scene(project, script_status=CS.approved)
    add_image(scene, CS.approved)
    add_audio(scene, CS.pending_approval)
    db_session.add(project)
    await db_session.flush()

    response = await api_client.post(
        f"/scenes/{scene.id}/clip/upload", files={"file": ("a.mp4", b"0" * 64, "video/mp4")}
    )

    assert response.status_code == 409
