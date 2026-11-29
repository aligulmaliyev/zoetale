import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.enums import ProjectStage
from app.db.models.asset import CompilationRenderAsset
from app.db.models.compilation import DEFAULT_TITLE_CARD_SECONDS, Compilation
from app.db.models.project import Project
from app.schemas.asset import _AssetRead
from app.schemas.scene import InvalidationRead
from app.services.export_service import MAX_COMPILATION_EPISODES, is_exportable
from app.services.media_service import media_url

CompilationTitle = Annotated[str, Field(min_length=1, max_length=200)]
ProjectIds = Annotated[
    list[uuid.UUID],
    Field(
        min_length=1,
        max_length=MAX_COMPILATION_EPISODES,
        description="Completed episodes of the series, in compilation order.",
    ),
]
TitleCardSeconds = Annotated[int, Field(ge=1, le=10, description="Length of each title card.")]


class CompilationRenderAssetRead(_AssetRead):
    compilation_id: uuid.UUID
    duration_ms: int | None
    render_snapshot: list[uuid.UUID] = Field(description="The episode renders used, in order.")
    has_end_card: bool = Field(
        description="M45: one Zoetale end card at the end (the owner's plan when queued)."
    )

    @classmethod
    def from_model(cls, render: CompilationRenderAsset) -> "CompilationRenderAssetRead":
        return cls(
            id=render.id,
            compilation_id=render.compilation_id,
            version=render.version,
            is_current=render.is_current,
            status=render.status,
            duration_ms=render.duration_ms,
            render_snapshot=[uuid.UUID(item) for item in render.render_snapshot],
            has_end_card=render.has_end_card,
            error_message=render.error_message,
            file_url=media_url("compilation-renders", render),
            created_at=render.created_at,
            updated_at=render.updated_at,
        )


class CompilationEpisodeRead(BaseModel):
    project_id: uuid.UUID
    title: str
    stage: ProjectStage
    is_completed: bool = Field(description="Completed, with an approved render.")


class CompilationRead(BaseModel):
    id: uuid.UUID
    series_id: uuid.UUID
    title: str
    has_title_cards: bool
    title_card_seconds: int
    episodes: list[CompilationEpisodeRead] = Field(description="In compilation order.")
    is_ready_to_render: bool = Field(description="It has episodes and every one is completed.")
    current_render: CompilationRenderAssetRead | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(
        cls, compilation: Compilation, episodes: Mapping[uuid.UUID, Project]
    ) -> "CompilationRead":
        items = [
            CompilationEpisodeRead(
                project_id=episode.id,
                title=episode.title,
                stage=episode.stage,
                is_completed=is_exportable(episode),
            )
            for project_id in compilation.project_ids
            if (episode := episodes.get(project_id)) is not None
        ]
        render = compilation.current_render
        return cls(
            id=compilation.id,
            series_id=compilation.series_id,
            title=compilation.title,
            has_title_cards=compilation.has_title_cards,
            title_card_seconds=compilation.title_card_seconds,
            episodes=items,
            is_ready_to_render=bool(items) and all(item.is_completed for item in items),
            current_render=(
                CompilationRenderAssetRead.from_model(render) if render is not None else None
            ),
            created_at=compilation.created_at,
            updated_at=compilation.updated_at,
        )


class CompilationList(BaseModel):
    compilations: list[CompilationRead]


class CompilationCreate(BaseModel):
    title: CompilationTitle
    project_ids: ProjectIds
    has_title_cards: bool = True
    title_card_seconds: TitleCardSeconds = DEFAULT_TITLE_CARD_SECONDS


class CompilationUpdate(BaseModel):
    """Only the fields sent are changed."""

    title: CompilationTitle | None = None
    project_ids: ProjectIds | None = None
    has_title_cards: bool | None = None
    title_card_seconds: TitleCardSeconds | None = None


class CompilationChangeRead(BaseModel):
    compilation: CompilationRead
    invalidations: list[InvalidationRead]
