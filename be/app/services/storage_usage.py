"""M38 (M23): the bytes each user's files take, and the storage quota.

- **Counting** (`reconcile`): every file under the user's folders (their projects and
  episodes, their series and library, `users/{id}`), each inode once, so a hard link (a
  dubbed copy, a library copy) is counted once.
- **Uploads** (`reserve_upload`) lock the usage row, refuse when the user is already at or
  over the quota (`409 storage_quota_exceeded`), and add their size in the same
  transaction; two uploads at once are ordered by the lock, so the quota is passed by at
  most one file.
- **Jobs** that write files are refused when queued while the user is over the quota (the
  request's `GenerationAccess` carries the usage), and mark the usage stale when they
  finish; deletes mark it stale too. The storage sweeper counts stale users every minute
  and everyone every 6 hours. A user found over the quota with a stale or older count is
  counted again before anything is refused.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.user import User
from app.db.models.user_storage_usage import UserStorageUsage
from app.services.entitlements import DefaultLimits, entitlements
from app.services.generation_access import check_disk_for_upload, current_access, quota_error
from app.storage.local import LocalStorage, project_dir_path, series_dir_path, user_dir_path

logger = logging.getLogger(__name__)

# A count older than this is redone before a user over the quota is refused.
RECOUNT_AFTER = timedelta(seconds=60)


@dataclass(frozen=True)
class StorageState:
    used_bytes: int
    limit_bytes: int
    reconciled_at: datetime | None
    is_stale: bool

    @property
    def is_over(self) -> bool:
        return self.used_bytes >= self.limit_bytes


# --- Counting ------------------------------------------------------------------------------------


async def count_bytes(session: AsyncSession, storage: LocalStorage, user_id: uuid.UUID) -> int:
    project_ids = await session.scalars(select(Project.id).where(Project.owner_id == user_id))
    series_ids = await session.scalars(select(Series.id).where(Series.owner_id == user_id))
    folders = [
        *(project_dir_path(id_) for id_ in project_ids),
        *(series_dir_path(id_) for id_ in series_ids),
        user_dir_path(user_id),
    ]
    return await storage.total_bytes(folders)


async def _locked_usage(session: AsyncSession, user_id: uuid.UUID) -> UserStorageUsage:
    await session.execute(
        insert(UserStorageUsage)
        .values(user_id=user_id, bytes=0, is_stale=True)
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    return (
        await session.scalars(
            select(UserStorageUsage)
            .where(UserStorageUsage.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()


async def _recount(session: AsyncSession, storage: LocalStorage, usage: UserStorageUsage) -> None:
    usage.bytes = await count_bytes(session, storage, usage.user_id)
    usage.is_stale = False
    usage.reconciled_at = datetime.now(UTC)


async def reconcile(session: AsyncSession, storage: LocalStorage, user_id: uuid.UUID) -> int:
    """Count the user's files again and store the result; commits. Returns the bytes."""
    usage = await _locked_usage(session, user_id)
    before = usage.bytes
    await _recount(session, storage, usage)
    used = usage.bytes
    await session.commit()
    if used != before:
        logger.info("Storage of user %s reconciled: %d -> %d bytes", user_id, before, used)
    return used


def _needs_recount(usage: UserStorageUsage, limit_bytes: int) -> bool:
    if usage.reconciled_at is None:
        return True
    if usage.bytes < limit_bytes:
        return False
    return usage.is_stale or datetime.now(UTC) - usage.reconciled_at > RECOUNT_AFTER


async def storage_state(
    session: AsyncSession, storage: LocalStorage, user: User, defaults: DefaultLimits
) -> StorageState:
    """The user's usage and limit; counted first when never counted, or when over the
    limit with a stale or older count (so nobody is refused on a wrong number)."""
    limit_bytes = (await entitlements(session, user, defaults)).storage_quota_bytes
    usage = await session.get(UserStorageUsage, user.id, populate_existing=True)
    if usage is None or _needs_recount(usage, limit_bytes):
        await reconcile(session, storage, user.id)
        usage = await _get_usage(session, user.id)
    return StorageState(
        used_bytes=usage.bytes,
        limit_bytes=limit_bytes,
        reconciled_at=usage.reconciled_at,
        is_stale=usage.is_stale,
    )


async def _get_usage(session: AsyncSession, user_id: uuid.UUID) -> UserStorageUsage:
    return (
        await session.scalars(
            select(UserStorageUsage)
            .where(UserStorageUsage.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).one()


# --- Writes --------------------------------------------------------------------------------------


async def reserve_upload(
    session: AsyncSession, storage: LocalStorage, user_id: uuid.UUID, size_bytes: int
) -> None:
    """An upload of `size_bytes` by the user: 409 `storage_quota_exceeded` when they are
    already at or over their quota, otherwise its size is added. Holds the usage row's lock
    until the caller commits, so uploads at once are decided one after the other. Outside a
    request (no limit known) the size is only added."""
    check_disk_for_upload()
    usage = await _locked_usage(session, user_id)
    access = current_access()
    limit_bytes = access.storage_limit_bytes if access is not None else None
    if limit_bytes is not None:
        if _needs_recount(usage, limit_bytes):
            await _recount(session, storage, usage)
        if usage.bytes >= limit_bytes:
            raise quota_error(usage.bytes, limit_bytes)
    usage.bytes += size_bytes


async def mark_stale(session: AsyncSession, user_id: uuid.UUID) -> None:
    """The user's files changed by an amount nobody measured (a job wrote, something was
    deleted); the sweeper counts them again. The caller commits."""
    await session.execute(
        insert(UserStorageUsage)
        .values(user_id=user_id, bytes=0, is_stale=True)
        .on_conflict_do_update(index_elements=["user_id"], set_={"is_stale": True})
    )


async def users_to_reconcile(
    session: AsyncSession, *, everyone_after: timedelta
) -> list[uuid.UUID]:
    """Users whose count is stale, missing, or older than `everyone_after`."""
    cutoff = datetime.now(UTC) - everyone_after
    rows = await session.scalars(
        select(User.id)
        .outerjoin(UserStorageUsage, UserStorageUsage.user_id == User.id)
        .where(
            UserStorageUsage.user_id.is_(None)
            | UserStorageUsage.is_stale
            | UserStorageUsage.reconciled_at.is_(None)
            | (UserStorageUsage.reconciled_at < cutoff)
        )
    )
    return list(rows)
