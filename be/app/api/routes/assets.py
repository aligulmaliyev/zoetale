import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse, Response

from app.api.deps import SessionDep, StorageDep
from app.providers.base import CLIP_REVIEW_FRAMES
from app.services import media_service
from app.services.media_service import AssetType, FileKind

router = APIRouter(prefix="/assets", tags=["assets"])

# A file never changes once published (new versions get new ids), so browsers may keep it.
_CACHE_CONTROL = "private, max-age=31536000, immutable"


@router.get(
    "/{asset_type}/{asset_id}/file",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/octet-stream": {}}},
        206: {"description": "Partial content (HTTP Range request)."},
    },
)
async def read_asset_file(
    asset_type: AssetType,
    asset_id: uuid.UUID,
    session: SessionDep,
    storage: StorageDep,
    kind: FileKind = "media",
    frame: Annotated[
        int, Query(ge=0, le=CLIP_REVIEW_FRAMES - 1, description="M33: a checked frame's number.")
    ] = 0,
    v: Annotated[int | None, Query(description="Asset version; only busts caches.")] = None,
    size: Annotated[
        Literal["full", "thumb"],
        Query(description="M36, images: `thumb` serves the 320 px JPEG when there is one."),
    ] = "full",
    download: Annotated[
        bool, Query(description="Send as an attachment (renders: named after the project).")
    ] = False,
) -> Response:
    """Stream an asset's file; supports `Range` requests for audio and video seeking. M49:
    with media in R2, a 302 to a presigned URL of the file (after the same checks)."""
    media_file = await media_service.get_media_file(
        session, storage, asset_type, asset_id, kind, frame, is_thumbnail=size == "thumb"
    )
    return storage.file_response(
        media_file.relative_path,
        media_type=media_file.media_type,
        headers={"Cache-Control": _CACHE_CONTROL},
        filename=media_file.download_name if download else None,
    )
