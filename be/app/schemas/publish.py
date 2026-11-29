import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.db.models.publish_kit import PublishKit


class ChapterRead(BaseModel):
    start_ms: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=100)


class PublishKitRead(BaseModel):
    project_id: uuid.UUID
    title: str
    description: str
    tags: list[str]
    chapters: list[ChapterRead] = Field(
        description="The first at 0; empty when the render has no scene timeline or too few "
        "chapters of at least 10 s."
    )
    thumbnail_url: str | None

    @classmethod
    def from_model(cls, kit: PublishKit) -> "PublishKitRead":
        return cls(
            project_id=kit.project_id,
            title=kit.title,
            description=kit.description,
            tags=[str(tag) for tag in kit.tags],
            chapters=[ChapterRead.model_validate(item) for item in kit.chapters],
            thumbnail_url=(
                f"/projects/{kit.project_id}/thumbnail/file?v={int(kit.updated_at.timestamp())}"
                if kit.thumbnail_path
                else None
            ),
        )

    @classmethod
    def empty(cls, project_id: uuid.UUID) -> "PublishKitRead":
        return cls(
            project_id=project_id,
            title="",
            description="",
            tags=[],
            chapters=[],
            thumbnail_url=None,
        )


class PublishKitUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=30)
    chapters: list[ChapterRead] | None = Field(default=None, max_length=30)

    def chapter_dicts(self) -> list[dict[str, Any]] | None:
        return None if self.chapters is None else [item.model_dump() for item in self.chapters]
