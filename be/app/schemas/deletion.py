"""M38: deleting several things at once, and what a delete frees."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DeletionType = Literal[
    "project",
    "series",
    "character",
    "short",
    "compilation",
    "music_track",
    "location",
    "thumbnails",
    "publish_kit",
    "voice_samples",
]


class DeletionRef(BaseModel):
    """One thing to delete. `thumbnails` and `publish_kit` name the project; `voice_samples`
    names the signed-in user."""

    model_config = ConfigDict(frozen=True)

    type: DeletionType
    id: uuid.UUID


class DeletionRequest(BaseModel):
    items: list[DeletionRef] = Field(min_length=1, max_length=50)


class DeletionPreviewItem(BaseModel):
    type: DeletionType
    id: uuid.UUID
    name: str
    bytes: int = Field(description="The space deleting it frees (files no other copy keeps).")
    problem: str | None = Field(description="Why it cannot be deleted now; null when it can.")
    code: str | None


class DeletionPreview(BaseModel):
    items: list[DeletionPreviewItem]
    total_bytes: int = Field(description="The space the items that can go would free.")


class DeletionSkipped(BaseModel):
    type: DeletionType
    id: uuid.UUID
    name: str
    code: str
    reason: str


class DeletionResult(BaseModel):
    deleted: list[DeletionRef]
    skipped: list[DeletionSkipped]
    freed_bytes: int


class StorageRead(BaseModel):
    """M38 (M23): the user's storage: bytes used, the quota, and when it was last counted
    (`is_stale`: files changed since, a count follows within a minute)."""

    used_bytes: int
    limit_bytes: int
    reconciled_at: datetime | None
    is_stale: bool


class VoiceSamplesRead(BaseModel):
    bytes: int


# --- Free up space (old versions) ----------------------------------------------------------------

CleanupAssetType = Literal[
    "images",
    "audio",
    "line-audio",
    "clips",
    "renders",
    "character-designs",
    "compilation-renders",
]


class CleanupRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset_type: CleanupAssetType
    asset_id: uuid.UUID


class CleanupVersion(BaseModel):
    """One old version that may go; the interface names it from these fields."""

    asset_type: CleanupAssetType
    asset_id: uuid.UUID
    version: int
    scene_number: int | None = Field(description="1-based; scene assets and line audio.")
    line_number: int | None = Field(description="1-based; line audio only.")
    image_kind: str | None = Field(description="`scene` or `end_frame`; images only.")
    character_name: str | None
    view: str | None = Field(description="The design view; character designs only.")
    compilation_title: str | None
    bytes: int
    created_at: datetime


class CleanupGroup(BaseModel):
    """The old versions of one project or series that may go."""

    owner_type: Literal["project", "series"]
    owner_id: uuid.UUID
    title: str
    versions: list[CleanupVersion]
    bytes: int


class CleanupList(BaseModel):
    groups: list[CleanupGroup]
    total_bytes: int


class CleanupRequest(BaseModel):
    items: list[CleanupRef] = Field(min_length=1, max_length=2000)


class CleanupResult(BaseModel):
    deleted_count: int
    skipped_count: int = Field(description="Versions that became protected meanwhile.")
    freed_bytes: int
