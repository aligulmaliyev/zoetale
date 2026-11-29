"""Dubbing: a narration project's copy in another language."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.storage.local import LocalStorage, clip_path, image_path
from app.workers.handlers import JobContext, handle_dub_project
from tests.factories import make_completed_project
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, run_job


async def test_a_dubbed_copy_translates_the_narration_and_keeps_the_media(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    source = make_completed_project(scene_count=2)
    db_session.add(source)
    await db_session.flush()
    for scene in source.scenes:
        image, clip = scene.current_image, scene.current_clip
        assert image is not None and clip is not None
        image.file_path = image_path(source.id, scene.id, 1, "image/png")
        await storage.write_bytes(image.file_path, tiny_png())
        clip.file_path = clip_path(source.id, scene.id, 1)
        await storage.write_bytes(clip.file_path, b"clip")
    await db_session.flush()

    job = body_of(
        await api_client.post(f"/projects/{source.id}/dub", json={"language": "tr-TR"}), 202
    )
    assert job["job_type"] == "dub_project" and job["project_id"] != str(source.id)
    await run_job(db_session, job["id"], handle_dub_project, job_context)

    copy = body_of(await api_client.get(f"/projects/{job['project_id']}"))
    assert copy["language"] == "tr-TR"
    assert copy["title"] == "Test project (tr-TR)"
    assert copy["voice_name"] == source.voice_name
    assert [scene["narration"] for scene in copy["scenes"]] == [
        f"tr-TR: {scene.narration}" for scene in source.scenes
    ]
    for scene in copy["scenes"]:
        assert scene["current_image"]["status"] == "pending_approval"
        assert scene["current_clip"]["status"] == "pending_approval"
        assert scene["current_audio"] is None
        served = await api_client.get(scene["current_image"]["file_url"])
        assert served.status_code == 200 and served.content == tiny_png()


async def test_only_a_narration_project_with_approved_images_is_dubbed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    source = make_completed_project(scene_count=2)
    db_session.add(source)
    await db_session.flush()
    url = f"/projects/{source.id}/dub"

    same = await api_client.post(url, json={"language": "en-GB"})
    assert same.status_code == 422
    image = source.scenes[0].current_image
    assert image is not None
    image.status = ContentStatus.pending_approval
    await db_session.flush()
    unapproved = await api_client.post(url, json={"language": "az-AZ"})
    assert unapproved.status_code == 409
