"""Helpers for series and episode API tests: save in-memory graphs, give design views
real files (image generation reads them as references), and run a job's handler."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.storage.local import LocalStorage, character_design_path
from app.workers.handlers import JobContext
from tests.fakes.providers import tiny_png


async def save(db_session: AsyncSession, *items: Series | Project) -> None:
    for item in items:
        db_session.add(item)
    await db_session.flush()


async def write_design_files(storage: LocalStorage, series: Series) -> None:
    """A tiny PNG for every current design view of every character."""
    for character in series.characters:
        for design in character.current_designs:
            relative_path = character_design_path(
                series.id, character.id, design.view.value, design.version, "image/png"
            )
            await storage.write_bytes(relative_path, tiny_png())
            design.file_path = relative_path


def body_of(response: Any, status_code: int = 200) -> dict[str, Any]:
    assert response.status_code == status_code, response.text
    body: dict[str, Any] = response.json()
    return body


async def run_job(db_session: AsyncSession, job_id: str, handler: Any, context: JobContext) -> Job:
    job = await db_session.get(Job, uuid.UUID(job_id))
    assert job is not None
    await handler(db_session, job, context)
    return job


async def animate_through_api(api: Any, project_id: str, drain: Any) -> dict[str, Any]:
    """The Animation stage through the REST API: motion prompts, the estimate, the clips
    (paid with the estimate), approval, and "Continue"; returns the project after it."""
    base = f"/projects/{project_id}"
    body_of(await api.post(f"{base}/motion-prompts/generate", json={}), 202)
    await drain()
    estimate = body_of(await api.get(f"{base}/clips/estimate"))
    queued = body_of(
        await api.post(f"{base}/clips/generate", json={"expected_cost_usd": estimate["total_usd"]}),
        202,
    )
    assert len(queued["jobs"]) == len(estimate["scenes"])
    await drain()
    project = body_of(await api.get(base))
    for scene in project["scenes"]:
        assert scene["motion_prompt"], scene
        assert scene["current_clip"]["status"] == "pending_approval", scene
        body_of(await api.post(f"/scenes/{scene['id']}/clip/approve"))
    advanced = body_of(await api.post(f"{base}/advance"))
    assert advanced["stage"] == "render"
    return advanced
