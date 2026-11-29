import asyncio
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.api.deps import SessionDep, SettingsDep
from app.media.ffmpeg import has_ffmpeg_filter, is_ffmpeg_available

router = APIRouter(tags=["health"])


class HealthRead(BaseModel):
    status: Literal["ok"]
    # M48: the release this server runs (`dev` outside a release image).
    version: str
    is_ffmpeg_available: bool
    # The ffmpeg build has the `subtitles` filter, so renders can burn in subtitles.
    can_burn_subtitles: bool


@router.get("/health")
async def read_health(session: SessionDep, settings: SettingsDep) -> HealthRead:
    """Liveness for the Docker healthcheck and the studio's connection banner. M48: the
    database is asked too; when it cannot be reached the answer is `503 unavailable` (M41)."""
    await session.execute(text("SELECT 1"))
    is_available = is_ffmpeg_available()
    can_burn_subtitles = is_available and await asyncio.to_thread(has_ffmpeg_filter, "subtitles")
    return HealthRead(
        status="ok",
        version=settings.app_version,
        is_ffmpeg_available=is_available,
        can_burn_subtitles=can_burn_subtitles,
    )
