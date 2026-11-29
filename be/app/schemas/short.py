import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.db.enums import ContentStatus, ShortFraming
from app.db.models.short import ShortVideo


class ShortCreate(BaseModel):
    scene_ids: list[uuid.UUID] = Field(
        min_length=1, max_length=40, description="The scenes to cut, in any order."
    )
    framing: ShortFraming = Field(
        default=ShortFraming.blur,
        description="`blur`: the whole frame over a blurred copy; `crop`: the centre fills it.",
    )
    has_captions: bool = Field(default=True, description="Burn in word-by-word captions.")


class ShortRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    scene_ids: list[uuid.UUID]
    framing: ShortFraming
    has_captions: bool
    has_end_card: bool = Field(
        description="M45: the Zoetale end card follows the cut (the owner's plan when queued)."
    )
    status: ContentStatus = Field(description="`generating`, then `pending_approval` (ready).")
    file_url: str | None
    duration_ms: int | None
    error_message: str | None
    created_at: datetime

    @classmethod
    def from_model(cls, short: ShortVideo) -> "ShortRead":
        return cls(
            id=short.id,
            project_id=short.project_id,
            scene_ids=[uuid.UUID(str(item)) for item in short.scene_ids],
            framing=short.framing,
            has_captions=short.has_captions,
            has_end_card=short.has_end_card,
            status=short.status,
            file_url=(
                f"/shorts/{short.id}/file?v={int(short.updated_at.timestamp())}"
                if short.file_path
                else None
            ),
            duration_ms=short.duration_ms,
            error_message=short.error_message,
            created_at=short.created_at,
        )


class ShortList(BaseModel):
    shorts: list[ShortRead]
