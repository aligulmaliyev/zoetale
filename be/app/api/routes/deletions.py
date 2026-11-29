"""M38: deleting several things at once, and the space a delete frees."""

from fastapi import APIRouter

from app.api.deps import SessionDep, StorageDep
from app.schemas.deletion import DeletionPreview, DeletionRequest, DeletionResult
from app.services import deletion_service

router = APIRouter(prefix="/deletions", tags=["deletions"])


@router.post("/preview")
async def preview_deletion(
    body: DeletionRequest, session: SessionDep, storage: StorageDep
) -> DeletionPreview:
    """Each item's name, the space deleting it frees, and why it cannot go now (if so).
    Changes nothing."""
    return await deletion_service.preview(session, body.items, storage=storage)


@router.post("")
async def delete_items(
    body: DeletionRequest, session: SessionDep, storage: StorageDep
) -> DeletionResult:
    """Delete each item with its own rules; what cannot go now is in `skipped` with why."""
    return await deletion_service.delete_items(session, body.items, storage=storage)
