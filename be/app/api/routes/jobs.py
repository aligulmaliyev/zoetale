import uuid

from fastapi import APIRouter

from app.api.deps import SessionDep
from app.schemas.job import JobRead
from app.services import job_cancel, job_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}")
async def read_job(job_id: uuid.UUID, session: SessionDep) -> JobRead:
    return JobRead.model_validate(await job_service.get_visible_job(session, job_id))


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: uuid.UUID, session: SessionDep) -> JobRead:
    """M36: cancel a queued job: it fails with "Cancelled", its asset with it, and its
    reservation is released. A clip or sound waiting on RunPod is cancelled there by the
    runner within seconds (GPU time recorded). 409 `job_running` while it runs."""
    return JobRead.model_validate(await job_cancel.cancel_job(session, job_id))
