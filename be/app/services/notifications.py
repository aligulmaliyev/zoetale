"""M51 C: in-app notifications (`plans/milestones/M51/M51-decisions.md` D18 to D25).

System notifications are written in the same moments as the M50 emails (`email_service`),
each in its own savepoint, whatever the user's email switches say. A user sees a
notification while it is live (`starts_at` passed, `ends_at` not) and meant for them (all,
their plan, or them alone); anything else is `404`, as a missing one. Announcements are
written, listed, and ended by admins only (`admin_notifications`).
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.enums import (
    NotificationAudience,
    NotificationEvent,
    NotificationKind,
    NotificationLevel,
    UserStatus,
)
from app.db.models.notification import Notification, NotificationState
from app.db.models.user import User
from app.errors import NotFoundError
from app.schemas.notification import NotificationItem, NotificationsRead
from app.services.platform_controls import plan_code_of
from app.studio_urls import STUDIO_PATH

logger = logging.getLogger(__name__)

LIST_LIMIT = 50


def studio_path(path: str = "") -> str:
    """A studio link stored on a notification (`/app` + `path`)."""
    return f"{STUDIO_PATH}{path}"


# --- System notifications (the M50 moments) -------------------------------------------------


async def notify(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    event: NotificationEvent,
    dedupe_key: str,
    data: dict[str, Any],
    link: str | None,
    level: NotificationLevel = NotificationLevel.info,
    is_popup: bool = False,
    merge: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> None:
    """One notification per `dedupe_key` for an active user; a second moment with the same
    key folds into it (`merge`). Its own savepoint: a failure never undoes the work it
    tells about."""
    try:
        async with session.begin_nested():
            status = await session.scalar(select(User.status).where(User.id == user_id))
            if status is not UserStatus.active:
                return
            inserted = await session.scalar(
                pg_insert(Notification)
                .values(
                    id=uuid.uuid4(),
                    kind=NotificationKind.system,
                    audience=NotificationAudience.user,
                    user_id=user_id,
                    title={},
                    body={},
                    link=link,
                    link_label={},
                    level=level,
                    is_popup=is_popup,
                    event=event,
                    data=data,
                    dedupe_key=dedupe_key,
                )
                .on_conflict_do_nothing(index_elements=[Notification.dedupe_key])
                .returning(Notification.id)
            )
            if inserted is None and merge is not None:
                row = await session.scalar(
                    select(Notification)
                    .where(Notification.dedupe_key == dedupe_key)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if row is not None:
                    row.data = merge(dict(row.data))
    except Exception:
        logger.exception("Could not write the %s notification", event.value)


# --- What a user sees -----------------------------------------------------------------------


def _live(now: datetime) -> ColumnElement[bool]:
    return and_(
        Notification.starts_at <= now,
        or_(Notification.ends_at.is_(None), Notification.ends_at > now),
    )


def _meant_for(user: User, plan_code: str) -> ColumnElement[bool]:
    return or_(
        Notification.audience == NotificationAudience.all,
        and_(
            Notification.audience == NotificationAudience.plan,
            Notification.audience_value == plan_code,
        ),
        and_(
            Notification.audience == NotificationAudience.user,
            Notification.user_id == user.id,
        ),
    )


async def _visible(session: AsyncSession, user: User, now: datetime) -> ColumnElement[bool]:
    return and_(_live(now), _meant_for(user, await plan_code_of(session, user)))


def _item(notification: Notification, state: NotificationState | None) -> NotificationItem:
    return NotificationItem(
        id=notification.id,
        kind=notification.kind,
        level=notification.level,
        title=dict(notification.title),
        body=dict(notification.body),
        link=notification.link,
        link_label=dict(notification.link_label),
        event=notification.event,
        data=dict(notification.data),
        is_popup=notification.is_popup,
        starts_at=notification.starts_at,
        seen_at=state.seen_at if state else None,
        read_at=state.read_at if state else None,
    )


async def list_for(
    session: AsyncSession, user: User, *, now: datetime | None = None
) -> NotificationsRead:
    """The bell: the newest 50 the user may see, how many of all they have not read, and
    the next pop-up (the oldest live one never shown to them)."""
    moment = now or datetime.now(UTC)
    visible = await _visible(session, user, moment)
    state = aliased(NotificationState)
    joined = select(Notification, state).outerjoin(
        state, and_(state.notification_id == Notification.id, state.user_id == user.id)
    )
    rows = (
        await session.execute(
            joined.where(visible)
            .order_by(Notification.starts_at.desc(), Notification.id.desc())
            .limit(LIST_LIMIT)
        )
    ).all()
    unread = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .outerjoin(state, and_(state.notification_id == Notification.id, state.user_id == user.id))
        .where(visible, or_(state.id.is_(None), state.read_at.is_(None)))
    )
    popup_row = (
        await session.execute(
            joined.where(
                visible,
                Notification.is_popup.is_(True),
                or_(state.id.is_(None), state.popup_shown_at.is_(None)),
            )
            .order_by(Notification.starts_at, Notification.id)
            .limit(1)
        )
    ).first()
    return NotificationsRead(
        items=[_item(notification, row_state) for notification, row_state in rows],
        unread_count=int(unread or 0),
        popup=_item(popup_row[0], popup_row[1]) if popup_row else None,
    )


async def _set(
    session: AsyncSession,
    user: User,
    notification_ids: list[uuid.UUID],
    columns: tuple[str, ...],
    now: datetime,
) -> None:
    """Set each column (`seen_at`, ...) of the user's states once (an earlier time stays)."""
    if not notification_ids:
        return
    values = [
        {"id": uuid.uuid4(), "notification_id": notification_id, "user_id": user.id}
        | dict.fromkeys(columns, now)
        for notification_id in notification_ids
    ]
    statement = pg_insert(NotificationState).values(values)
    await session.execute(
        statement.on_conflict_do_update(
            constraint="uq_notification_states_notification_id",
            set_={
                column: func.coalesce(getattr(NotificationState, column), now) for column in columns
            }
            | {"updated_at": now},
        )
    )


async def _visible_one(
    session: AsyncSession, user: User, notification_id: uuid.UUID, now: datetime
) -> uuid.UUID:
    found = await session.scalar(
        select(Notification.id).where(
            Notification.id == notification_id, await _visible(session, user, now)
        )
    )
    if found is None:
        raise NotFoundError("Notification not found.")
    return found


async def mark(
    session: AsyncSession,
    user: User,
    notification_id: uuid.UUID,
    *,
    columns: tuple[str, ...],
    now: datetime | None = None,
) -> None:
    """Mark one notification the user can see (404 otherwise); commits."""
    moment = now or datetime.now(UTC)
    found = await _visible_one(session, user, notification_id, moment)
    await _set(session, user, [found], columns, moment)
    await session.commit()


async def mark_all(
    session: AsyncSession, user: User, *, columns: tuple[str, ...], now: datetime | None = None
) -> None:
    """Mark every notification the user can see now; commits."""
    moment = now or datetime.now(UTC)
    ids = list(
        await session.scalars(select(Notification.id).where(await _visible(session, user, moment)))
    )
    await _set(session, user, ids, columns, moment)
    await session.commit()
