"""The publish kit: title, description, tags, chapters, and a thumbnail."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.storage.local import LocalStorage, image_path
from app.workers.handlers import JobContext, handle_generate_thumbnail, handle_write_publish_kit
from tests.factories import make_completed_project
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, run_job


async def test_the_kit_is_written_with_chapters_from_the_render_timeline(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    project = make_completed_project(scene_count=3)
    db_session.add(project)
    await db_session.flush()
    render = project.current_render
    assert render is not None
    render.scene_timeline = [
        {"scene_id": str(scene.id), "start_ms": index * 12000, "end_ms": (index + 1) * 12000}
        for index, scene in enumerate(project.scenes)
    ]
    await db_session.flush()

    empty = body_of(await api_client.get(f"/projects/{project.id}/publish-kit"))
    assert (empty["title"], empty["thumbnail_url"]) == ("", None)
    job = body_of(await api_client.post(f"/projects/{project.id}/publish-kit/generate"), 202)
    await run_job(db_session, job["id"], handle_write_publish_kit, job_context)

    kit = body_of(await api_client.get(f"/projects/{project.id}/publish-kit"))
    assert kit["title"] == "Test project (posted)"
    assert kit["tags"] == ["one", "two"]
    assert kit["chapters"] == [
        {"start_ms": 0, "title": "Chapter 1"},
        {"start_ms": 12000, "title": "Chapter 2"},
        {"start_ms": 24000, "title": "Chapter 3"},
    ]
    edited = body_of(
        await api_client.patch(
            f"/projects/{project.id}/publish-kit", json={"title": " My title ", "tags": ["x", " "]}
        )
    )
    assert (edited["title"], edited["tags"]) == ("My title", ["x"])


async def test_a_thumbnail_is_drawn_from_the_first_scene_image(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project = make_completed_project(scene_count=2)
    db_session.add(project)
    await db_session.flush()
    first = project.scenes[0].current_image
    assert first is not None
    first.file_path = image_path(project.id, project.scenes[0].id, 1, "image/png")
    await storage.write_bytes(first.file_path, tiny_png())
    await db_session.flush()

    job = body_of(await api_client.post(f"/projects/{project.id}/thumbnail/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_thumbnail, job_context)

    kit = body_of(await api_client.get(f"/projects/{project.id}/publish-kit"))
    assert kit["thumbnail_url"] is not None
    image = await api_client.get(kit["thumbnail_url"])
    assert image.status_code == 200 and image.content
    calls = job_context.image_provider.calls  # type: ignore[attr-defined]
    assert calls[-1]["has_reference"] is True
