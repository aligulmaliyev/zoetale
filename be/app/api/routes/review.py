from fastapi import APIRouter

from app.api.deps import SessionDep
from app.schemas.project import ProjectList, ProjectSummary
from app.services import review_service

router = APIRouter(prefix="/review-queue", tags=["review"])


@router.get("")
async def review_queue(session: SessionDep) -> ProjectList:
    """The user's projects and episodes with something waiting for review, latest first."""
    projects = await review_service.list_review_queue(session)
    return ProjectList(projects=[ProjectSummary.from_model(project) for project in projects])
