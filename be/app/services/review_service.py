"""What waits for the user's review, across their projects and episodes."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus
from app.db.models.project import Project
from app.services.ownership import only_visible


def review_count(project: Project) -> int:
    """What waits for the user in a project: every `pending_approval` scene script and
    current asset (image, audio, clip, line audio, render). Uses only current rows."""
    pending = ContentStatus.pending_approval
    count = 0
    for scene in project.scenes:
        count += scene.script_status == pending
        statuses = [
            asset.status
            for asset in (scene.current_image, scene.current_audio, scene.current_clip)
            if asset is not None
        ]
        statuses += [line.current_audio.status for line in scene.lines if line.current_audio]
        count += statuses.count(pending)
    if project.current_render is not None and project.current_render.status == pending:
        count += 1
    return count


async def list_review_queue(session: AsyncSession) -> Sequence[Project]:
    """Every narration project and episode of the user with something waiting for review,
    most recently changed first."""
    statement = only_visible(select(Project).order_by(Project.updated_at.desc()), Project.owner_id)
    projects = (await session.scalars(statement)).all()
    return [project for project in projects if review_count(project) > 0]
