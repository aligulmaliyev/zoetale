"""M51 C: announcements in the admin panel (`/admin/notifications`): write one (to everyone,
a plan, or one user; scheduled, with a pop-up or not), list them with how many users saw
and read each, end one early. Every change is audited."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.enums import NotificationAudience, NotificationKind
from app.db.models.billing import Plan
from app.db.models.notification import Notification, NotificationState
from app.db.models.user import User
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.schemas.notification import AdminNotificationRead, NotificationCreate
from app.services.admin_service import audit

ADMIN_LIST_LIMIT = 200


NotificationStatus = Literal["scheduled", "live", "ended"]


def _status(notification: Notification, now: datetime) -> NotificationStatus:
    if notification.ends_at is not None and notification.ends_at <= now:
        return "ended"
    return "scheduled" if notification.starts_at > now else "live"


async def admin_list(
    session: AsyncSession, *, now: datetime | None = None
) -> list[AdminNotificationRead]:
    """Every announcement, newest first, with how many users saw and read each."""
    moment = now or datetime.now(UTC)
    seen = (
        select(func.count())
        .where(
            NotificationState.notification_id == Notification.id,
            NotificationState.seen_at.is_not(None),
        )
        .correlate(Notification)
        .scalar_subquery()
    )
    read = (
        select(func.count())
        .where(
            NotificationState.notification_id == Notification.id,
            NotificationState.read_at.is_not(None),
        )
        .correlate(Notification)
        .scalar_subquery()
    )
    target = aliased(User)
    author = aliased(User)
    rows = (
        await session.execute(
            select(Notification, seen, read, target.email, author.email)
            .outerjoin(target, target.id == Notification.user_id)
            .outerjoin(author, author.id == Notification.created_by)
            .where(Notification.kind == NotificationKind.announcement)
            .order_by(Notification.created_at.desc(), Notification.id)
            .limit(ADMIN_LIST_LIMIT)
        )
    ).all()
    return [
        AdminNotificationRead(
            id=notification.id,
            title=dict(notification.title),
            body=dict(notification.body),
            link=notification.link,
            link_label=dict(notification.link_label),
            level=notification.level,
            audience=notification.audience,
            audience_value=notification.audience_value,
            user_id=notification.user_id,
            user_email=user_email,
            is_popup=notification.is_popup,
            starts_at=notification.starts_at,
            ends_at=notification.ends_at,
            created_by_email=author_email,
            created_at=notification.created_at,
            seen_count=int(seen_count or 0),
            read_count=int(read_count or 0),
            status=_status(notification, moment),
        )
        for notification, seen_count, read_count, user_email, author_email in rows
    ]


async def create_announcement(
    session: AsyncSession, body: NotificationCreate, actor: User
) -> AdminNotificationRead:
    """Write an announcement (audited); commits. 422 for an unknown plan or user."""
    if (
        body.audience is NotificationAudience.plan
        and await session.scalar(select(Plan.id).where(Plan.code == body.audience_value)) is None
    ):
        raise InvalidInputError("No plan has this code.", {"reason": "plan"})
    if body.audience is NotificationAudience.user and await session.get(User, body.user_id) is None:
        raise InvalidInputError("No user has this id.", {"reason": "user"})
    now = datetime.now(UTC)
    notification = Notification(
        kind=NotificationKind.announcement,
        audience=body.audience,
        audience_value=body.audience_value,
        user_id=body.user_id,
        title=body.title.model_dump(),
        body=body.body.model_dump(),
        link=body.link,
        link_label=body.link_label.model_dump() if body.link_label else {},
        level=body.level,
        is_popup=body.is_popup,
        starts_at=body.starts_at or now,
        ends_at=body.ends_at,
        created_by=actor.id,
        data={},
    )
    session.add(notification)
    await session.flush()
    audit(
        session,
        actor,
        "notification.created",
        target_type="notification",
        target_id=notification.id,
        after={
            "title": body.title.en,
            "audience": body.audience.value,
            "audience_value": body.audience_value,
            "user_id": str(body.user_id) if body.user_id else None,
            "is_popup": body.is_popup,
        },
    )
    await session.commit()
    return await _admin_one(session, notification.id)


async def _admin_one(session: AsyncSession, notification_id: uuid.UUID) -> AdminNotificationRead:
    for read in await admin_list(session):
        if read.id == notification_id:
            return read
    raise NotFoundError("Notification not found.")


async def end_announcement(
    session: AsyncSession, notification_id: uuid.UUID, actor: User
) -> AdminNotificationRead:
    """End an announcement now (audited); commits. 409 when it has already ended."""
    notification = await session.get(
        Notification, notification_id, with_for_update=True, populate_existing=True
    )
    if notification is None or notification.kind is not NotificationKind.announcement:
        raise NotFoundError("Notification not found.")
    now = datetime.now(UTC)
    if notification.ends_at is not None and notification.ends_at <= now:
        raise InvalidTransitionError("This notification has already ended.")
    notification.ends_at = now
    if notification.starts_at > now:
        notification.starts_at = now
    audit(
        session,
        actor,
        "notification.ended",
        target_type="notification",
        target_id=notification.id,
    )
    await session.commit()
    return await _admin_one(session, notification.id)
