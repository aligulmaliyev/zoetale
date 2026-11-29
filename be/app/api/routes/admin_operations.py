"""M43 B to E: users, product control, and operations in the admin panel
(`plans/milestones/M43/M43-decisions.md`). Like every `/admin` route: 404 without an admin
session."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import FileResponse

from app.api.deps import AdminDep, ObjectStorageDep, SessionDep, SettingsDep, StorageDep
from app.db.enums import EngineName, FeatureKey
from app.schemas.admin_operations import (
    AdminUserProfile,
    AnalyticsRead,
    AnnouncementAdminRead,
    AnnouncementWrite,
    ApproveOldest,
    ApproveOldestResult,
    ContentRead,
    EngineSwitchRead,
    EngineSwitchUpdate,
    EntitlementsUpdate,
    FeatureFlagRead,
    FeatureFlagUpdate,
    FlagUser,
    InviteCreate,
    InviteRead,
    MaintenanceAdminRead,
    MaintenanceWrite,
    OpsHealthRead,
    ProvidersRead,
    SearchRead,
    SpendAlerts,
    UserNoteCreate,
    UserTagsUpdate,
    UserWork,
)
from app.services import admin_operations, media_service

router = APIRouter(prefix="/admin", tags=["admin"])


# --- Users -----------------------------------------------------------------------------------


@router.get("/users/{user_id}/profile")
async def read_user_profile(
    user_id: uuid.UUID, admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> AdminUserProfile:
    """Plan, credits, revenue and cost, sign-ins, notes, tags, and entitlement overrides."""
    return await admin_operations.profile(session, user_id, settings)


@router.post("/users/{user_id}/notes", status_code=status.HTTP_201_CREATED)
async def add_user_note(
    user_id: uuid.UUID,
    body: UserNoteCreate,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserProfile:
    await admin_operations.add_note(session, user_id, body.body, admin)
    return await admin_operations.profile(session, user_id, settings)


@router.delete("/users/{user_id}/notes/{note_id}")
async def delete_user_note(
    user_id: uuid.UUID,
    note_id: uuid.UUID,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserProfile:
    await admin_operations.delete_note(session, user_id, note_id, admin)
    return await admin_operations.profile(session, user_id, settings)


@router.put("/users/{user_id}/tags")
async def set_user_tags(
    user_id: uuid.UUID,
    body: UserTagsUpdate,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserProfile:
    await admin_operations.set_tags(session, user_id, body.tags, admin)
    return await admin_operations.profile(session, user_id, settings)


@router.put("/users/{user_id}/entitlements")
async def set_user_entitlements(
    user_id: uuid.UUID,
    body: EntitlementsUpdate,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserProfile:
    """Every entitlement key at once; null clears its override (the plan decides)."""
    await admin_operations.set_entitlements(session, user_id, body.values, admin)
    return await admin_operations.profile(session, user_id, settings)


@router.get("/users/{user_id}/work")
async def read_user_work(user_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> UserWork:
    """The user's projects and series, read only (audited as `user.work_viewed`)."""
    return await admin_operations.user_work(session, user_id, admin)


@router.post("/users/{user_id}/flag")
async def flag_user(
    user_id: uuid.UUID,
    body: FlagUser,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserProfile:
    """Tag the user `flagged`, with an optional note and an optional disable."""
    await admin_operations.flag_user(session, user_id, body.note, body.disable, admin)
    return await admin_operations.profile(session, user_id, settings)


# --- Feature flags, engines, announcements, maintenance, spend alerts ------------------------


@router.get("/flags")
async def list_flags(admin: AdminDep, session: SessionDep) -> list[FeatureFlagRead]:
    return await admin_operations.list_flags(session)


@router.put("/flags/{key}")
async def update_flag(
    key: FeatureKey, body: FeatureFlagUpdate, admin: AdminDep, session: SessionDep
) -> list[FeatureFlagRead]:
    await admin_operations.update_flag(session, key, body, admin)
    return await admin_operations.list_flags(session)


@router.get("/engines")
async def list_engines(admin: AdminDep, session: SessionDep) -> list[EngineSwitchRead]:
    return await admin_operations.list_engines(session)


@router.put("/engines/{engine}")
async def update_engine(
    engine: EngineName, body: EngineSwitchUpdate, admin: AdminDep, session: SessionDep
) -> list[EngineSwitchRead]:
    """Off needs a reason; queued jobs of an engine that is off wait, running ones finish."""
    await admin_operations.update_engine(session, engine, body, admin)
    return await admin_operations.list_engines(session)


@router.get("/announcements")
async def list_announcements(admin: AdminDep, session: SessionDep) -> list[AnnouncementAdminRead]:
    return await admin_operations.list_announcements(session)


@router.post("/announcements", status_code=status.HTTP_201_CREATED)
async def create_announcement(
    body: AnnouncementWrite, admin: AdminDep, session: SessionDep
) -> list[AnnouncementAdminRead]:
    await admin_operations.create_announcement(session, body, admin)
    return await admin_operations.list_announcements(session)


@router.put("/announcements/{announcement_id}")
async def update_announcement(
    announcement_id: uuid.UUID, body: AnnouncementWrite, admin: AdminDep, session: SessionDep
) -> list[AnnouncementAdminRead]:
    await admin_operations.update_announcement(session, announcement_id, body, admin)
    return await admin_operations.list_announcements(session)


@router.delete("/announcements/{announcement_id}")
async def delete_announcement(
    announcement_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> list[AnnouncementAdminRead]:
    await admin_operations.delete_announcement(session, announcement_id, admin)
    return await admin_operations.list_announcements(session)


@router.get("/maintenance")
async def read_maintenance(admin: AdminDep, session: SessionDep) -> MaintenanceAdminRead:
    return await admin_operations.read_maintenance(session)


@router.put("/maintenance")
async def set_maintenance(
    body: MaintenanceWrite, admin: AdminDep, session: SessionDep
) -> MaintenanceAdminRead:
    """On: every state-changing studio request is 503 `maintenance` and nothing new starts."""
    await admin_operations.set_maintenance(session, body, admin)
    return await admin_operations.read_maintenance(session)


@router.get("/spend-alerts")
async def read_spend_alerts(admin: AdminDep, session: SessionDep) -> SpendAlerts:
    return await admin_operations.read_spend_alerts(session)


@router.put("/spend-alerts")
async def set_spend_alerts(body: SpendAlerts, admin: AdminDep, session: SessionDep) -> SpendAlerts:
    await admin_operations.set_spend_alerts(session, body, admin)
    return await admin_operations.read_spend_alerts(session)


# --- Invites and the waitlist ---------------------------------------------------------------


@router.get("/invites")
async def list_invites(admin: AdminDep, session: SessionDep) -> list[InviteRead]:
    return await admin_operations.list_invites(session)


@router.post("/invites", status_code=status.HTTP_201_CREATED)
async def create_invites(
    body: InviteCreate, admin: AdminDep, session: SessionDep
) -> list[InviteRead]:
    """1 to 50 single-use codes (`/sign-in?invite=CODE`)."""
    await admin_operations.create_invites(session, body, admin)
    return await admin_operations.list_invites(session)


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_invite(invite_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    """An unused code only (409 once used)."""
    await admin_operations.delete_invite(session, invite_id, admin)


@router.post("/waitlist/approve-oldest")
async def approve_oldest(
    body: ApproveOldest, admin: AdminDep, session: SessionDep
) -> ApproveOldestResult:
    return await admin_operations.approve_oldest(session, body.count, admin)


# --- Providers, health, analytics -----------------------------------------------------------


@router.get("/providers")
async def read_providers(
    admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> ProvidersRead:
    return await admin_operations.providers(session, settings)


@router.get("/health")
async def read_health(
    admin: AdminDep, session: SessionDep, settings: SettingsDep, object_storage: ObjectStorageDep
) -> OpsHealthRead:
    return await admin_operations.health(session, settings, object_storage)


@router.get("/analytics")
async def read_analytics(admin: AdminDep, session: SessionDep) -> AnalyticsRead:
    return await admin_operations.analytics(session)


# --- Content review -------------------------------------------------------------------------


@router.get("/content")
async def read_content(admin: AdminDep, session: SessionDep) -> ContentRead:
    return await admin_operations.content(session)


@router.get(
    "/media/{media_type}/{asset_id}",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def read_media(
    media_type: Literal["images", "renders"],
    asset_id: uuid.UUID,
    admin: AdminDep,
    session: SessionDep,
    storage: StorageDep,
) -> Response:
    """Any user's scene image (its thumbnail when there is one) or render, for review."""
    media_file = await media_service.get_media_file(
        session, storage, media_type, asset_id, "media", is_thumbnail=media_type == "images"
    )
    return storage.file_response(
        media_file.relative_path,
        media_type=media_file.media_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


# --- Search ---------------------------------------------------------------------------------


@router.get("/search")
async def search(
    admin: AdminDep, session: SessionDep, q: Annotated[str, Query(max_length=200)] = ""
) -> SearchRead:
    """Users by email, projects and series by title, transactions by id (2+ characters)."""
    return await admin_operations.search(session, q)
