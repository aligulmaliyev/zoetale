"""M51 B (`plans/milestones/M51/M51-decisions.md` D13 to D17): an admin deletes a user and
all their data. Only the risky parts: who may, and that exactly that user's data goes."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    CreditBucket,
    CreditEntryKind,
    JobStatus,
    JobType,
    UserRole,
    UserStatus,
)
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.billing import CreditEntry
from app.db.models.email import EmailMessage
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.user import User
from app.errors import InvalidTransitionError
from app.schemas.admin import AdminUserDelete
from app.services.account_service import admin_delete_user, finish_account_deletions
from app.storage.local import LocalStorage, project_dir_path, series_dir_path
from tests.accounts import account_client, account_settings, csrf, sign_in
from tests.factories import make_completed_episode, make_completed_project

ADA = "ada@example.com"
MAX = "max@example.com"
ROOT = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"


@dataclass
class Member:
    api: AsyncClient
    user_id: uuid.UUID
    series_id: uuid.UUID
    project_ids: list[uuid.UUID]


async def _member(
    api: AsyncClient, db_session: AsyncSession, storage: LocalStorage, email: str
) -> Member:
    user_id = uuid.UUID(str((await sign_in(api, email))["id"]))
    series, episode, _, _ = make_completed_episode()
    narration = make_completed_project()
    for row in (series, episode, narration):
        row.owner_id = user_id
    db_session.add_all([series, episode, narration])
    db_session.add(
        CreditEntry(
            user_id=user_id,
            kind=CreditEntryKind.admin_grant,
            bucket=CreditBucket.lasting,
            delta=100,
            note="kept for accounting",
        )
    )
    await db_session.flush()
    for project_id in (episode.id, narration.id):
        await storage.write_bytes(f"{project_dir_path(project_id)}/file.bin", b"x")
    await storage.write_bytes(f"{series_dir_path(series.id)}/file.bin", b"x")
    return Member(api, user_id, series.id, [episode.id, narration.id])


@dataclass
class Setup:
    admin: AsyncClient
    admin_id: uuid.UUID
    ada: Member
    max_: Member


@pytest.fixture
async def setup(db_session: AsyncSession, storage: LocalStorage) -> AsyncIterator[Setup]:
    root = User(email=ROOT, display_name="Root", role=UserRole.admin, acknowledgements=[])
    db_session.add(root)
    await db_session.flush()
    settings = account_settings(admin_public_base_url=ADMIN_ORIGIN)
    async with (
        account_client(db_session, settings, storage=storage) as admin,
        account_client(db_session, settings, storage=storage) as ada_api,
        account_client(db_session, settings, storage=storage) as max_api,
    ):
        signed_in = await admin.post("/auth/admin/dev-login", json={"email": ROOT})
        assert signed_in.status_code == 200, signed_in.text
        ada = await _member(ada_api, db_session, storage, ADA)
        max_ = await _member(max_api, db_session, storage, MAX)
        yield Setup(admin, root.id, ada, max_)


def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["admin_csrf"], "Origin": ADMIN_ORIGIN}


async def _delete(
    setup: Setup, user_id: uuid.UUID, email: str, *, reason: str = "Asked by email"
) -> tuple[int, dict[str, object]]:
    response = await setup.admin.post(
        f"/admin/users/{user_id}/delete",
        json={"confirm_email": email, "reason": reason},
        headers=_admin_headers(setup.admin),
    )
    body: dict[str, object] = response.json() if response.content else {}
    return response.status_code, body


async def _owned(db_session: AsyncSession, model: type, user_id: uuid.UUID) -> int:
    owner = model.owner_id  # type: ignore[attr-defined]
    return int(await db_session.scalar(select(func.count()).where(owner == user_id)) or 0)


async def test_only_an_admin_session_can_delete_a_user(
    setup: Setup, db_session: AsyncSession, storage: LocalStorage
) -> None:
    path = f"/admin/users/{setup.ada.user_id}/delete"
    body = {"confirm_email": ADA, "reason": "Asked by email"}

    by_member = await setup.max_.api.post(path, json=body, headers=csrf(setup.max_.api))
    settings = account_settings(allowed_emails=[ADA, MAX, ROOT])
    async with account_client(db_session, settings, storage=storage) as anonymous:
        signed_out = await anonymous.post(path, json=body)
        # The admin's own studio session is no admin session either.
        await sign_in(anonymous, ROOT)
        admins_app_session = await anonymous.post(path, json=body, headers=csrf(anonymous))

    assert (by_member.status_code, signed_out.status_code, admins_app_session.status_code) == (
        404,
        404,
        404,
    )
    user = await db_session.get(User, setup.ada.user_id, populate_existing=True)
    assert user is not None and user.status is UserStatus.active
    assert await _owned(db_session, Project, setup.ada.user_id) == 2


async def test_it_deletes_exactly_that_users_data_and_keeps_the_money_records(
    setup: Setup, db_session: AsyncSession, storage: LocalStorage
) -> None:
    ada, max_ = setup.ada, setup.max_

    status, _ = await _delete(setup, ada.user_id, "ADA@example.com ")
    assert status == 202

    user = await db_session.get(User, ada.user_id, populate_existing=True)
    assert user is not None and user.status is UserStatus.deleting
    assert user.closed_by_admin_at is not None
    assert (await ada.api.get("/auth/me")).status_code == 401
    assert await _owned(db_session, Project, ada.user_id) == 0
    assert await _owned(db_session, Series, ada.user_id) == 0
    for project_id in ada.project_ids:
        assert not storage.resolve(project_dir_path(project_id)).exists()
    assert not storage.resolve(series_dir_path(ada.series_id)).exists()
    # The other user is untouched.
    assert await _owned(db_session, Project, max_.user_id) == 2
    assert await _owned(db_session, Series, max_.user_id) == 1
    for project_id in max_.project_ids:
        assert storage.resolve(project_dir_path(project_id)).exists()
    assert storage.resolve(series_dir_path(max_.series_id)).exists()
    assert (await max_.api.get("/auth/me")).status_code == 200
    # The audit keeps the reason and a masked email, never the address.
    entry = await db_session.scalar(
        select(AdminAuditEntry).where(
            AdminAuditEntry.action == "user.deleted",
            AdminAuditEntry.target_id == str(ada.user_id),
        )
    )
    assert entry is not None and entry.actor_id == setup.admin_id
    assert entry.after is not None and entry.after["reason"] == "Asked by email"
    assert ADA not in str(entry.after) and str(entry.after["email"]).startswith("a")

    # The sweep removes the row; the ledger stays without a user, the other's with theirs.
    assert await finish_account_deletions(db_session) == 1
    assert await db_session.get(User, ada.user_id, populate_existing=True) is None
    kept = list(
        await db_session.scalars(
            select(CreditEntry.user_id).where(CreditEntry.note == "kept for accounting")
        )
    )
    assert sorted(kept, key=str) == sorted([None, max_.user_id], key=str)
    # The email says the team closed it.
    message = await db_session.scalar(
        select(EmailMessage).where(EmailMessage.dedupe_key == f"account_deleted:{ada.user_id}")
    )
    assert message is not None and message.payload == {"by_admin": True}


async def test_refusals_leave_the_user_as_they_were(setup: Setup, db_session: AsyncSession) -> None:
    ada = setup.ada

    wrong_email, _ = await _delete(setup, ada.user_id, MAX)
    yourself, own = await _delete(setup, setup.admin_id, ROOT)
    no_reason, _ = await _delete(setup, ada.user_id, ADA, reason="")
    db_session.add(
        Job(
            owner_id=ada.user_id,
            series_id=ada.series_id,
            job_type=JobType.render_compilation,
            status=JobStatus.queued,
        )
    )
    await db_session.flush()
    busy, jobs = await _delete(setup, ada.user_id, ADA)
    missing, _ = await _delete(setup, uuid.uuid4(), ADA)

    assert (wrong_email, yourself, no_reason, busy, missing) == (422, 409, 422, 409, 404)
    assert own["error"]["details"]["reason"] == "self"  # type: ignore[index]
    details = jobs["error"]["details"]  # type: ignore[index]
    assert details["reason"] == "jobs_in_progress" and details["job_count"] == 1
    user = await db_session.get(User, ada.user_id, populate_existing=True)
    assert user is not None and user.status is UserStatus.active
    assert await _owned(db_session, Project, ada.user_id) == 2


async def test_the_last_active_admin_is_never_deleted(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    acting = User(email="acting@example.com", role=UserRole.admin, acknowledgements=[])
    last = User(email="last@example.com", role=UserRole.admin, acknowledgements=[])
    db_session.add_all([acting, last])
    await db_session.flush()
    # Only `last` stays an active admin (the acting admin's role was just taken away);
    # rolled back with the test.
    await db_session.execute(
        update(User)
        .where(User.role == UserRole.admin, User.id != last.id)
        .values(status=UserStatus.disabled)
    )

    with pytest.raises(InvalidTransitionError) as refused:
        await admin_delete_user(
            db_session,
            last.id,
            AdminUserDelete(confirm_email="last@example.com", reason="Leaving"),
            acting,
            storage=storage,
        )

    assert refused.value.details["reason"] == "last_admin"
    stored = await db_session.get(User, last.id, populate_existing=True)
    assert stored is not None and stored.status is UserStatus.active
