import uuid
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.enums import JobStatus, JobType


class CharacterDraftRead(BaseModel):
    """A character drafted from a name or phrase; saved (edited or not) with
    `POST /series/{series_id}/characters`."""

    name: str
    personality: str
    visual_description: str
    voice_style: str


class SceneRewriteRead(BaseModel):
    """A rewrite suggestion for one scene; applied with the usual scene and line edits."""

    narration: str = Field(description="Narration projects: the new text; empty for episodes.")
    lines: list[str] = Field(description="Episodes: the new text of each line, in order.")
    image_prompt: str


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    project_id: uuid.UUID | None = Field(description="Project and episode work.")
    series_id: uuid.UUID | None = Field(description="Series work (character designs, previews).")
    target_id: uuid.UUID | None
    attempts: int
    payload: dict[str, Any]
    result: dict[str, Any] | None = Field(
        description="Small outputs that are not assets (e.g. a suggest_voices job's "
        "`design_job_id` or `designed_voice_skipped`); null otherwise."
    )
    character_draft: CharacterDraftRead | None = Field(
        default=None, description="A succeeded draft_character job's draft; null otherwise."
    )
    scene_rewrite: SceneRewriteRead | None = Field(
        default=None, description="A succeeded rewrite_scene job's suggestion; null otherwise."
    )
    estimated_cost_usd: float | None = Field(
        default=None,
        description="Paid work: the estimate reserved against the series' spending limit.",
    )
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    run_after: datetime
    # Render jobs only: 0-100 while running (throttled), null before the first report.
    progress_percent: int | None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def _read_character_draft(self) -> Self:
        is_draft = self.job_type in (JobType.draft_character, JobType.describe_character_photos)
        if is_draft and self.result is not None:
            self.character_draft = CharacterDraftRead.model_validate(self.result)
        if self.job_type is JobType.rewrite_scene and self.result is not None:
            self.scene_rewrite = SceneRewriteRead.model_validate(self.result)
        return self


class JobList(BaseModel):
    jobs: list[JobRead]


class ImagesQueuedRead(BaseModel):
    jobs: list[JobRead]
    is_awaiting_reference: bool
