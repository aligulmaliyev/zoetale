"""M43: what the studio shows about the platform (features, paused engines, maintenance,
announcements)."""

from fastapi import APIRouter

from app.api.deps import MemberDep, SessionDep
from app.schemas.platform import (
    AnnouncementRead,
    FeaturesRead,
    MaintenanceRead,
    PausedEngineRead,
    PlatformStatusRead,
)
from app.services import platform_controls

router = APIRouter(tags=["platform"])


@router.get("/features")
async def read_features(user: MemberDep, session: SessionDep) -> FeaturesRead:
    """The features an admin switched off for the signed-in user (the studio hides them)."""
    disabled = await platform_controls.disabled_features(session, user)
    return FeaturesRead(disabled=sorted(disabled))


@router.get("/status")
async def read_status(user: MemberDep, session: SessionDep) -> PlatformStatusRead:
    """Maintenance, paused engines, and the announcements live for the user."""
    controls = await platform_controls.controls(session)
    return PlatformStatusRead(
        maintenance=MaintenanceRead(
            is_on=controls.maintenance.is_on, message=dict(controls.maintenance.message)
        ),
        paused_engines=[
            PausedEngineRead(engine=engine, reason=reason)
            for engine, reason in sorted(controls.disabled_engines.items())
        ],
        announcements=[
            AnnouncementRead(
                id=row.id,
                level=row.level,
                text=row.text,
                starts_at=row.starts_at,
                ends_at=row.ends_at,
            )
            for row in await platform_controls.live_announcements(session, user)
        ],
    )
