import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.enums import ContentStatus, MusicRole, MusicSource
from app.db.models.music_track import MusicTrack
from app.services.generation_access import UnavailableCode

TrackTitle = Annotated[str, Field(min_length=1, max_length=200)]
MusicPrompt = Annotated[str, Field(min_length=1, max_length=1000)]


def music_file_url(track: MusicTrack) -> str | None:
    """Relative to the API base; changes when the track does (a new id per file)."""
    return f"/music-tracks/{track.id}/file" if track.file_path is not None else None


class MusicTrackRead(BaseModel):
    id: uuid.UUID
    series_id: uuid.UUID | None = Field(description="A series' library track; null otherwise.")
    project_id: uuid.UUID | None = Field(
        description="A narration project's own library track; null otherwise."
    )
    role: MusicRole
    title: str
    source: MusicSource
    status: ContentStatus
    file_url: str | None
    mime_type: str | None
    duration_ms: int | None
    size_bytes: int | None
    model: str | None = Field(description="Generated tracks: the model that made it.")
    prompt_snapshot: str | None = Field(description="Generated tracks: the full prompt sent.")
    rights_confirmed_at: datetime | None = Field(
        description="Uploads: when the user confirmed they hold the rights."
    )
    error_message: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, track: MusicTrack) -> "MusicTrackRead":
        return cls(
            id=track.id,
            series_id=track.series_id,
            project_id=track.project_id,
            role=track.role,
            title=track.title,
            source=track.source,
            status=track.status,
            file_url=music_file_url(track),
            mime_type=track.mime_type,
            duration_ms=track.duration_ms,
            size_bytes=track.size_bytes,
            model=track.model,
            prompt_snapshot=track.prompt_snapshot,
            rights_confirmed_at=track.rights_confirmed_at,
            error_message=track.error_message,
            created_at=track.created_at,
            updated_at=track.updated_at,
        )


class MusicGenerationRead(BaseModel):
    """Whether tracks can be generated, with which model, and at what price each."""

    is_available: bool
    unavailable_reason: str | None
    unavailable_code: UnavailableCode | None = Field(
        default=None,
        description="M31b: `no_api_key` or `engine_not_allowed` for the reasons the "
        "interface translates; null otherwise.",
    )
    model: str
    price_usd: float = Field(description="Per generated track (0 with the placeholder).")


class MusicLibraryRead(BaseModel):
    tracks: list[MusicTrackRead] = Field(description="Oldest first.")
    generation: MusicGenerationRead
    max_upload_bytes: int
    intro_max_seconds: int


class MusicGenerateRequest(BaseModel):
    role: MusicRole
    title: TrackTitle
    prompt: MusicPrompt = Field(
        description="What the music is like; it is always generated instrumental."
    )
    expected_cost_usd: float = Field(ge=0, description="The price the user was shown.")
