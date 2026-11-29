"""M51 C: in-app notifications: the studio's bell and pop-up (`/notifications`, the
signed-in user's own only) and the admin panel's announcements (`/admin/notifications`)."""

import uuid

from fastapi import APIRouter, status

from app.api.deps import AdminDep, MemberDep, SessionDep
from app.schemas.notification import AdminNotificationRead, NotificationCreate, NotificationsRead
from app.services import admin_notifications, notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])
admin_router = APIRouter(prefix="/admin/notifications", tags=["admin"])


@router.get("")
async def list_notifications(user: MemberDep, session: SessionDep) -> NotificationsRead:
    """The newest 50 notifications the user may see now, how many they have not read, and
    the next pop-up to open."""
    return await notifications.list_for(session, user)


@router.post("/seen", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_seen(user: MemberDep, session: SessionDep) -> None:
    """The bell's panel was opened."""
    await notifications.mark_all(session, user, columns=("seen_at",))


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(user: MemberDep, session: SessionDep) -> None:
    """ "Mark all as read"."""
    await notifications.mark_all(session, user, columns=("seen_at", "read_at"))


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(notification_id: uuid.UUID, user: MemberDep, session: SessionDep) -> None:
    """One notification read (opened, or "Got it"). 404 for one the user cannot see."""
    await notifications.mark(session, user, notification_id, columns=("seen_at", "read_at"))


@router.post("/{notification_id}/popup-shown", status_code=status.HTTP_204_NO_CONTENT)
async def mark_popup_shown(
    notification_id: uuid.UUID, user: MemberDep, session: SessionDep
) -> None:
    """Its pop-up opened: it never opens again for this user. 404 for one the user cannot
    see."""
    await notifications.mark(session, user, notification_id, columns=("seen_at", "popup_shown_at"))


@admin_router.get("")
async def list_announcements(admin: AdminDep, session: SessionDep) -> list[AdminNotificationRead]:
    """Every announcement, newest first, with how many saw and read each."""
    return await admin_notifications.admin_list(session)


@admin_router.post("", status_code=status.HTTP_201_CREATED)
async def create_announcement(
    body: NotificationCreate, admin: AdminDep, session: SessionDep
) -> AdminNotificationRead:
    """Write an announcement (to everyone, a plan, or one user). 422 for an unknown plan or
    user."""
    return await admin_notifications.create_announcement(session, body, admin)


@admin_router.post("/{notification_id}/end")
async def end_announcement(
    notification_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> AdminNotificationRead:
    """End an announcement now (409 when it already has)."""
    return await admin_notifications.end_announcement(session, notification_id, admin)
