import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.models.location import Location

LocationName = Annotated[str, Field(min_length=1, max_length=80)]
LocationDescription = Annotated[str, Field(max_length=1000)]


class LocationRead(BaseModel):
    id: uuid.UUID
    position: int
    name: str
    description: str = Field(description="English: what the place looks like.")
    file_url: str = Field(description="Relative to the API base URL.")
    created_at: datetime

    @classmethod
    def from_model(cls, location: Location) -> "LocationRead":
        return cls(
            id=location.id,
            position=location.position,
            name=location.name,
            description=location.description,
            file_url=f"/locations/{location.id}/file",
            created_at=location.created_at,
        )


class LocationFromScene(BaseModel):
    scene_id: uuid.UUID = Field(description="An episode scene of the series, image approved.")
    name: LocationName
    description: LocationDescription = ""


class LocationUpdate(BaseModel):
    name: LocationName | None = None
    description: LocationDescription | None = None
