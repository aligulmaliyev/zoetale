"""Deleting an account (CLAUDE.md §5 "Account deletion", M22).

`delete_account` (the request): the user types their email to confirm; with no job of theirs
queued or running, every series, episode, and narration project of theirs is deleted with
its files, every session ends, every designed voice of theirs is released, their key
retires, and the user becomes `deleting` (sign-in is refused).

`finish_account_deletions` (the voice sweep, afterwards): once every designed voice of a
deleting user is deleted on Google (with the key that made it) and that key has been
destroyed, every remaining row of theirs (jobs, costs, voice replacements, designed voice
records, acknowledgements) and the user are removed. A voice Google keeps refusing to
delete leaves the user `deleting` for manual cleanup (the sweep logs it).

`admin_delete_user` (M51 B): the same deletion, started by an admin from the admin panel, with
a reason in the audit log; never for oneself or the last active admin. The account's email
then says the Zoetale team closed it. Money records (the credit ledger, payments) stay
without the user when the row goes (`ON DELETE SET NULL`).
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ApiKeyStatus, DesignedVoiceStatus, UserRole, UserStatus
from app.db.models.designed_voice import DesignedVoice
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.user import User, UserSession
from app.db.models.user_api_key import UserApiKey
from app.db.models.voice_replacement import VoiceReplacement
from app.email.addresses import mask_email
from app.errors import InvalidInputError, InvalidTransitionError, NotFoundError
from app.schemas.admin import AdminUserDelete
from app.services import email_service
from app.services.admin_service import audit
from app.services.api_key_service import destroy_if_unused
from app.services.auth_service import normalize_email
from app.services.designed_voices import now_utc
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.services.state_machine import (
    set_api_key_status,
    set_designed_voice_status,
    set_user_status,
)
from app.storage.local import LocalStorage, project_dir_path, series_dir_path, user_dir_path

logger = logging.getLogger(__name__)


async def delete_account(
    session: AsyncSession, user: User, confirm_email: str, *, storage: LocalStorage
) -> None:
    """Delete the user's work and start removing the account; commits. 422 unless
    `confirm_email` is their email; 409 while any job of theirs is queued or running."""
    if user.email is None or normalize_email(confirm_email) != user.email:
        raise InvalidInputError("Type your email address exactly to confirm.")
    locked = await session.scalar(select(User).where(User.id == user.id).with_for_update())
    if locked is None:
        raise InvalidTransitionError("This account no longer exists.")
    if await _active_job_count(session, locked.id):
        raise InvalidTransitionError(
            "Wait until your running generations and renders finish, then delete your account.",
            {"reason": "jobs_in_progress"},
        )
    await _remove(session, locked, storage=storage, by="the user")


async def admin_delete_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    body: AdminUserDelete,
    actor: User,
    *,
    storage: LocalStorage,
) -> None:
    """M51 B: an admin deletes a user and all their data (the same deletion as `DELETE
    /account`); commits with the audit entry (the reason, the user's id and masked email).
    409 for oneself, the last active admin, a user already being deleted, and while the
    user has queued or running jobs (`details.job_count`); 422 unless `confirm_email` is
    the user's email."""
    locked = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if locked is None:
        raise NotFoundError("User not found.")
    if locked.id == actor.id:
        raise InvalidTransitionError("You cannot delete your own account here.", {"reason": "self"})
    if locked.status is UserStatus.deleting:
        raise InvalidTransitionError(
            "This account is already being deleted.", {"reason": "already_deleting"}
        )
    if locked.email is None or normalize_email(body.confirm_email) != locked.email:
        raise InvalidInputError("Type the user's email address exactly to confirm.")
    if locked.role is UserRole.admin and locked.status is UserStatus.active:
        other_admins = await session.scalar(
            select(func.count()).where(
                User.role == UserRole.admin,
                User.status == UserStatus.active,
                User.id != locked.id,
            )
        )
        if not other_admins:
            raise InvalidTransitionError("This is the last active admin.", {"reason": "last_admin"})
    job_count = await _active_job_count(session, locked.id)
    if job_count:
        raise InvalidTransitionError(
            "This user has queued or running jobs. Cancel them, then delete the user.",
            {"reason": "jobs_in_progress", "job_count": job_count},
        )
    locked.closed_by_admin_at = datetime.now(UTC)
    audit(
        session,
        actor,
        "user.deleted",
        target_type="user",
        target_id=locked.id,
        after={
            "reason": body.reason,
            "user_id": str(locked.id),
            "email": mask_email(locked.email),
        },
    )
    await _remove(session, locked, storage=storage, by=f"admin {actor.id}")


async def _active_job_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    count = await session.scalar(
        select(func.count()).where(Job.owner_id == user_id, Job.status.in_(ACTIVE_JOB_STATUSES))
    )
    return int(count or 0)


async def _remove(session: AsyncSession, locked: User, *, storage: LocalStorage, by: str) -> None:
    """The deletion itself (the caller locked the user and checked it may go); commits,
    then removes the files (disk or R2 `media/` prefixes)."""
    set_user_status(locked, UserStatus.deleting)
    project_ids = list(
        await session.scalars(select(Project.id).where(Project.owner_id == locked.id))
    )
    series_ids = list(await session.scalars(select(Series.id).where(Series.owner_id == locked.id)))
    # Episodes (and narration projects) first: casts and lines refer to characters.
    await session.execute(delete(Project).where(Project.owner_id == locked.id))
    await session.execute(delete(Series).where(Series.owner_id == locked.id))
    await session.execute(delete(UserSession).where(UserSession.user_id == locked.id))
    await _release_voices(session, locked.id)
    for key in await session.scalars(
        select(UserApiKey).where(
            UserApiKey.user_id == locked.id, UserApiKey.status == ApiKeyStatus.active
        )
    ):
        set_api_key_status(key, ApiKeyStatus.retiring, now=now_utc())
        await destroy_if_unused(session, key)
    await session.commit()
    for project_id in project_ids:
        await storage.remove_dir(project_dir_path(project_id))
    for series_id in series_ids:
        await storage.remove_dir(series_dir_path(series_id))
    await storage.remove_dir(user_dir_path(locked.id))
    logger.info(
        "Account %s deleted by %s: %d project(s) and %d series removed",
        locked.id,
        by,
        len(project_ids),
        len(series_ids),
    )


async def _release_voices(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Every designed voice of the user that is still on Google goes to the sweep."""
    now = now_utc()
    voices = await session.scalars(
        select(DesignedVoice).where(
            DesignedVoice.owner_id == user_id,
            DesignedVoice.status.in_((DesignedVoiceStatus.candidate, DesignedVoiceStatus.in_use)),
        )
    )
    for voice in voices:
        set_designed_voice_status(voice, DesignedVoiceStatus.released, now=now)


async def finish_account_deletions(session: AsyncSession) -> int:
    """Remove every `deleting` user whose voices and keys are gone; returns how many. The
    caller commits."""
    finished = 0
    users = await session.scalars(select(User).where(User.status == UserStatus.deleting))
    for user in list(users):
        has_voices = await session.scalar(
            select(
                exists().where(
                    DesignedVoice.owner_id == user.id,
                    DesignedVoice.status != DesignedVoiceStatus.deleted,
                )
            )
        )
        has_keys = await session.scalar(select(exists().where(UserApiKey.user_id == user.id)))
        if has_voices or has_keys:
            continue
        for model in (GenerationCost, Job, VoiceReplacement, DesignedVoice):
            await session.execute(delete(model).where(model.owner_id == user.id))
        # M50: "Your account is deleted" (the address stays on that one row until it is
        # sent); the user's other email rows are masked now.
        await email_service.queue_account_deleted(session, user)
        await session.delete(user)
        finished += 1
        logger.info("Account %s is removed", user.id)
    return finished
