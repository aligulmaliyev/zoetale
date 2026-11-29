"""M51 C (`plans/milestones/M51/M51-decisions.md` D18 to D25): in-app notifications. Only the
risky part: permissions. A user reads and marks only their own states, a one-user
notification is invisible to everyone else, and only an admin session writes one."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import NotificationAudience, NotificationKind, UserRole
from app.db.models.notification import Notification, NotificationState
from app.db.models.user import User
from tests.accounts import account_client, account_settings, csrf, sign_in

ADA = "ada@example.com"
MAX = "max@example.com"
ROOT = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"
ANNOUNCEMENT = {
    "title": {"en": "New voices", "az": "Yeni səslər"},
    "body": {"en": "Twelve new voices are in.", "az": "On iki yeni səs əlavə olundu."},
}


@dataclass
class Setup:
    ada: AsyncClient
    max_: AsyncClient
    ada_id: uuid.UUID
    max_id: uuid.UUID
    admin: AsyncClient


@pytest.fixture
async def setup(db_session: AsyncSession) -> AsyncIterator[Setup]:
    db_session.add(User(email=ROOT, display_name="Root", role=UserRole.admin, acknowledgements=[]))
    await db_session.flush()
    settings = account_settings(admin_public_base_url=ADMIN_ORIGIN, allowed_emails=[ADA, MAX, ROOT])
    async with (
        account_client(db_session, settings) as ada,
        account_client(db_session, settings) as max_,
        account_client(db_session, settings) as admin,
    ):
        ada_id = uuid.UUID(str((await sign_in(ada, ADA))["id"]))
        max_id = uuid.UUID(str((await sign_in(max_, MAX))["id"]))
        signed_in = await admin.post("/auth/admin/dev-login", json={"email": ROOT})
        assert signed_in.status_code == 200, signed_in.text
        yield Setup(ada, max_, ada_id, max_id, admin)


def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["admin_csrf"], "Origin": ADMIN_ORIGIN}


async def _bell(client: AsyncClient) -> dict[str, Any]:
    response = await client.get("/notifications")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _ids(bell: dict[str, Any]) -> set[str]:
    return {item["id"] for item in bell["items"]}


async def _states(db_session: AsyncSession, notification_id: str) -> dict[uuid.UUID, Any]:
    rows = await db_session.scalars(
        select(NotificationState).where(
            NotificationState.notification_id == uuid.UUID(notification_id)
        )
    )
    return {state.user_id: state for state in rows}


async def test_only_an_admin_session_writes_or_lists_announcements(
    setup: Setup, db_session: AsyncSession
) -> None:
    async with account_client(db_session, account_settings(allowed_emails=[ROOT])) as root_app:
        await sign_in(root_app, ROOT)
        for client in (setup.ada, root_app):
            created = await client.post(
                "/admin/notifications", json=ANNOUNCEMENT, headers=csrf(client)
            )
            listed = await client.get("/admin/notifications")
            ended = await client.post(
                f"/admin/notifications/{uuid.uuid4()}/end", headers=csrf(client)
            )
            assert (created.status_code, listed.status_code, ended.status_code) == (404, 404, 404)
    assert (
        await db_session.scalar(
            select(Notification.id).where(Notification.kind == NotificationKind.announcement)
        )
        is None
    )

    created = await setup.admin.post(
        "/admin/notifications", json=ANNOUNCEMENT, headers=_admin_headers(setup.admin)
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "live"
    assert _ids(await _bell(setup.ada)) == {created.json()["id"]}


async def test_a_one_user_notification_is_invisible_to_everyone_else(
    setup: Setup, db_session: AsyncSession
) -> None:
    created = await setup.admin.post(
        "/admin/notifications",
        json={**ANNOUNCEMENT, "audience": "user", "user_id": str(setup.ada_id), "is_popup": True},
        headers=_admin_headers(setup.admin),
    )
    assert created.status_code == 201, created.text
    only_ada = created.json()["id"]

    ada_bell, max_bell = await _bell(setup.ada), await _bell(setup.max_)
    assert _ids(ada_bell) == {only_ada} and ada_bell["popup"]["id"] == only_ada
    assert _ids(max_bell) == set() and max_bell["popup"] is None and max_bell["unread_count"] == 0
    for path in (f"/notifications/{only_ada}/read", f"/notifications/{only_ada}/popup-shown"):
        response = await setup.max_.post(path, headers=csrf(setup.max_))
        assert response.status_code == 404, path
    await setup.max_.post("/notifications/read-all", headers=csrf(setup.max_))
    await setup.max_.post("/notifications/seen", headers=csrf(setup.max_))
    assert await _states(db_session, only_ada) == {}

    # Not yet live, or ended: invisible to Ada too.
    db_session.add_all(
        [
            Notification(
                kind=NotificationKind.announcement,
                audience=NotificationAudience.user,
                user_id=setup.ada_id,
                title=ANNOUNCEMENT["title"],
                body=ANNOUNCEMENT["body"],
                starts_at=datetime.now(UTC) + timedelta(days=1),
                data={},
            ),
            Notification(
                kind=NotificationKind.announcement,
                audience=NotificationAudience.user,
                user_id=setup.ada_id,
                title=ANNOUNCEMENT["title"],
                body=ANNOUNCEMENT["body"],
                ends_at=datetime.now(UTC) - timedelta(minutes=1),
                data={},
            ),
        ]
    )
    await db_session.flush()
    assert _ids(await _bell(setup.ada)) == {only_ada}


async def test_a_user_marks_only_their_own_state(setup: Setup, db_session: AsyncSession) -> None:
    created = await setup.admin.post(
        "/admin/notifications",
        json={**ANNOUNCEMENT, "is_popup": True},
        headers=_admin_headers(setup.admin),
    )
    everyone = created.json()["id"]

    shown = await setup.max_.post(
        f"/notifications/{everyone}/popup-shown", headers=csrf(setup.max_)
    )
    read = await setup.max_.post(f"/notifications/{everyone}/read", headers=csrf(setup.max_))
    no_csrf = await setup.ada.post(f"/notifications/{everyone}/read")

    assert (shown.status_code, read.status_code, no_csrf.status_code) == (204, 204, 403)
    states = await _states(db_session, everyone)
    assert set(states) == {setup.max_id}
    assert states[setup.max_id].read_at is not None
    assert states[setup.max_id].popup_shown_at is not None
    ada_bell, max_bell = await _bell(setup.ada), await _bell(setup.max_)
    assert ada_bell["unread_count"] == 1 and ada_bell["popup"]["id"] == everyone
    assert max_bell["unread_count"] == 0 and max_bell["popup"] is None

    # The admin's counts follow each user's own state.
    listed = (await setup.admin.get("/admin/notifications")).json()
    assert [(row["seen_count"], row["read_count"]) for row in listed] == [(1, 1)]
