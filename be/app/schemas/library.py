import uuid

from pydantic import BaseModel, Field

from app.db.enums import ProjectStage
from app.schemas.project import Language
from app.schemas.series import SeriesRead


class LibraryRead(BaseModel):
    """M29: the user's character library, a hidden series of their own."""

    series: SeriesRead | None = Field(
        description="The library's characters live in this series; null until it exists "
        "(`POST /library`). Its characters use the normal character endpoints."
    )
    max_characters: int


class LibraryCreate(BaseModel):
    language: Language = Field(
        description="The library's language (names drafted from a phrase, voice samples); "
        "used only when the library is created."
    )


class SeriesCopyRead(BaseModel):
    """M34: a series character copied from a library character."""

    character_id: uuid.UUID
    name: str
    series_id: uuid.UUID
    series_title: str


class NarrationUseRead(BaseModel):
    """M34: a narration project whose cast holds a library character."""

    project_id: uuid.UUID
    title: str
    stage: ProjectStage


class CharacterUsageRead(BaseModel):
    """M34: where a character is used: the series copies of a library character and the
    narration projects that cast it (both empty for a series character)."""

    series_copies: list[SeriesCopyRead]
    narration_projects: list[NarrationUseRead]
