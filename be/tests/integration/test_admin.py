"""M38: the admin panel. Its routes are 404 for anyone but a live admin session on the admin
origin (an app session of the same admin included); admin sign-in refuses everyone but an
active admin; admin sessions have their own age and idle limits; every change is audited;
a disabled user cannot sign in and their queued jobs never start."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import (
    CostKind,
    JobStatus,
    JobType,
    SessionScope,
    UserRole,
    UserStatus,
    WaitlistStatus,
)
from app.db.models.access_grant import AccessGrant
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.user import User, UserSession
from app.db.models.waitlist_request import WaitlistRequest
from app.main import create_app
from app.services.job_service import claim_next_job
from tests.factories import make_project
from tests.integration.test_auth import (
    ALLOWED,
    FakeIdentityProvider,
    _client,
    _google,
    _settings,
)

ADMIN = "root@example.com"
ADMIN_ORIGIN = "http://admin.test"
APP_ORIGIN = "http://app.test"


def _admin_settings(**changes: object) -> Settings:
    defaults: dict[str, object] = {"allowed_emails": [ALLOWED, ADMIN]}
    return _settings(admin_public_base_url=ADMIN_ORIGIN, **{**defaults, **changes})


@pytest.fixture
def identity_provider() -> FakeIdentityProvider:
    return FakeIdentityProvider()


@pytest.fixture
async def admin_user(db_session: AsyncSession) -> User:
    user = User(email=ADMIN, display_name="Root", role=UserRole.admin, acknowledgements=[])
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.fixture
async def member(db_session: AsyncSession) -> User:
    user = User(email=ALLOWED, display_name="Ada", acknowledgements=[])
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.fixture
async def api(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider
) -> AsyncIterator[AsyncClient]:
    async with _client(db_session, _admin_settings(), identity_provider) as client:
        yield client


async def _admin_login(client: AsyncClient, email: str = ADMIN) -> int:
    response = await client.post("/auth/admin/dev-login", json={"email": email})
    return response.status_code


def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["admin_csrf"], "Origin": ADMIN_ORIGIN}


def _admin_get_paths() -> list[str]:
    spec = create_app(_admin_settings()).openapi()
    return [
        path.removeprefix("/api/v1")
        for path, operations in spec["paths"].items()
        if path.startswith("/api/v1/admin/") and "get" in operations and "{" not in path
    ]


# --- Who may use the admin routes ----------------------------------------------------------------


async def test_every_admin_route_is_404_without_an_admin_session(
    api: AsyncClient, admin_user: User, member: User
) -> None:
    paths = _admin_get_paths()
    assert "/admin/overview" in paths and "/admin/costs.csv" in paths

    # Signed out.
    for path in paths:
        assert (await api.get(path)).status_code == 404, path
    # A member's app session.
    assert (await api.post("/auth/dev-login", json={"email": ALLOWED})).status_code == 200
    for path in paths:
        assert (await api.get(path)).status_code == 404, path
    # The admin's own app session is no admin session either.
    assert (await api.post("/auth/dev-login", json={"email": ADMIN})).status_code == 200
    for path in paths:
        assert (await api.get(path)).status_code == 404, path

    assert await _admin_login(api) == 200
    for path in paths:
        assert (await api.get(path)).status_code == 200, path


async def test_an_admin_session_does_not_open_the_app(api: AsyncClient, admin_user: User) -> None:
    assert await _admin_login(api) == 200
    assert api.cookies.get("admin_session") and not api.cookies.get("session")

    assert (await api.get("/auth/me")).status_code == 401
    assert (await api.get("/auth/admin/me")).json()["email"] == ADMIN


async def test_admin_changes_need_the_admin_origin_and_csrf_token(
    api: AsyncClient, admin_user: User, member: User
) -> None:
    assert await _admin_login(api) == 200
    path = f"/admin/users/{member.id}/sessions/end"

    no_csrf = await api.post(path, headers={"Origin": ADMIN_ORIGIN})
    app_origin = await api.post(
        path, headers={"X-CSRF-Token": api.cookies["admin_csrf"], "Origin": APP_ORIGIN}
    )

    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["details"]["reason"] == "csrf"
    assert app_origin.status_code == 403
    assert app_origin.json()["error"]["details"]["reason"] == "origin"
    assert (await api.post(path, headers=_admin_headers(api))).status_code == 204


# --- Admin sign-in -------------------------------------------------------------------------------


async def test_admin_sign_in_refuses_everyone_but_an_active_admin(
    api: AsyncClient, db_session: AsyncSession, admin_user: User, member: User
) -> None:
    for email in (ALLOWED, "stranger@example.com"):
        response = await api.post("/auth/admin/dev-login", json={"email": email})
        assert response.status_code == 403
        assert response.json()["error"]["details"]["reason"] == "no_access"
    assert await db_session.scalar(select(User).where(User.email == "stranger@example.com")) is None
    assert await db_session.scalar(select(UserSession)) is None

    admin_user.status = UserStatus.disabled
    await db_session.flush()
    assert await _admin_login(api) == 403


async def test_the_admin_panel_has_no_google_sign_in(
    api: AsyncClient, identity_provider: FakeIdentityProvider, admin_user: User
) -> None:
    """M40: admins sign in with a password; the admin Google route is gone, and a Google
    sign-in (even an admin's) only ever signs in to the studio."""
    assert (await api.get("/auth/admin/google/login")).status_code == 404

    assert (await api.get("/auth/google/login")).status_code == 302
    assert identity_provider.redirects == ["http://app.test/api/v1/auth/google/callback"]
    identity_provider.identity = _google(ADMIN)
    signed_in = await api.get("/auth/google/callback")
    assert signed_in.headers["location"] == "http://app.test/app"
    assert api.cookies.get("session") and not api.cookies.get("admin_session")


async def test_a_demoted_admin_loses_the_admin_session(
    api: AsyncClient, db_session: AsyncSession, admin_user: User
) -> None:
    assert await _admin_login(api) == 200
    admin_user.role = UserRole.user
    await db_session.flush()

    assert (await api.get("/admin/overview")).status_code == 404


@pytest.mark.parametrize(
    ("age", "idle", "is_alive"),
    [
        (timedelta(hours=1), timedelta(minutes=10), True),
        (timedelta(hours=1), timedelta(minutes=61), False),
        (timedelta(hours=12, minutes=1), timedelta(minutes=1), False),
    ],
)
async def test_admin_sessions_have_their_own_age_and_idle_limits(
    api: AsyncClient,
    db_session: AsyncSession,
    admin_user: User,
    age: timedelta,
    idle: timedelta,
    is_alive: bool,
) -> None:
    assert await _admin_login(api) == 200
    admin_session = await db_session.scalar(select(UserSession))
    assert admin_session is not None and admin_session.scope is SessionScope.admin
    now = datetime.now(UTC)
    assert admin_session.expires_at - now < timedelta(hours=12, minutes=1)
    admin_session.expires_at = now - age + timedelta(hours=12)
    admin_session.last_seen_at = now - idle
    await db_session.flush()

    assert ((await api.get("/admin/overview")).status_code == 200) is is_alive
    assert ((await db_session.scalar(select(UserSession))) is not None) is is_alive


async def test_the_overview_gives_the_credit_factor(api: AsyncClient, admin_user: User) -> None:
    """M42: the panel shows credits beside dollars, at the server's CREDIT_COST_USD."""
    assert await _admin_login(api) == 200
    body = (await api.get("/admin/overview")).json()
    assert body["credit_cost_usd"] == "0.004"


# --- Users, access, audit ------------------------------------------------------------------------


async def test_disabling_a_user_ends_their_sessions_is_audited_and_stops_their_jobs(
    db_session: AsyncSession,
    identity_provider: FakeIdentityProvider,
    admin_user: User,
    member: User,
) -> None:
    settings = _admin_settings()
    async with _client(db_session, settings, identity_provider) as user_client:
        assert (await user_client.post("/auth/dev-login", json={"email": ALLOWED})).is_success
    project = make_project()
    project.owner_id = member.id
    db_session.add(project)
    await db_session.flush()
    job = Job(
        job_type=JobType.render_video,
        status=JobStatus.queued,
        owner_id=member.id,
        project_id=project.id,
        payload={},
    )
    db_session.add(job)
    await db_session.flush()

    async with _client(db_session, settings, identity_provider) as admin_client:
        assert await _admin_login(admin_client) == 200
        response = await admin_client.patch(
            f"/admin/users/{member.id}",
            json={"status": "disabled"},
            headers=_admin_headers(admin_client),
        )
        assert response.status_code == 200 and response.json()["status"] == "disabled"

        oneself = await admin_client.patch(
            f"/admin/users/{admin_user.id}",
            json={"role": "user"},
            headers=_admin_headers(admin_client),
        )
        assert oneself.status_code == 409

    remaining = await db_session.scalars(
        select(UserSession).where(UserSession.user_id == member.id)
    )
    assert list(remaining) == []
    (entry,) = await db_session.scalars(select(AdminAuditEntry))
    assert (entry.actor_id, entry.action, entry.target_id) == (
        admin_user.id,
        "user.status",
        str(member.id),
    )
    assert (entry.before, entry.after) == ({"status": "active"}, {"status": "disabled"})

    # Their queued job waits: the claim skips it while they are disabled.
    assert await claim_next_job(db_session) is None
    member.status = UserStatus.active
    await db_session.flush()
    claimed = await claim_next_job(db_session)
    assert claimed is not None and claimed.id == job.id

    # And they cannot sign in again.
    member.status = UserStatus.disabled
    await db_session.flush()
    async with _client(db_session, settings, identity_provider) as user_client:
        refused = await user_client.post("/auth/dev-login", json={"email": ALLOWED})
    assert refused.status_code == 403


async def test_an_access_grant_lets_an_email_sign_in_and_is_audited(
    db_session: AsyncSession, identity_provider: FakeIdentityProvider, admin_user: User
) -> None:
    settings = _admin_settings(allowed_emails=[])
    guest = "guest@example.com"
    async with _client(db_session, settings, identity_provider) as client:
        assert (await client.post("/auth/dev-login", json={"email": guest})).status_code == 403

        assert await _admin_login(client) == 200
        added = await client.post(
            "/admin/access-grants",
            json={"email": "Guest@Example.com", "note": "beta"},
            headers=_admin_headers(client),
        )
        assert added.status_code == 201 and added.json()[0]["email"] == guest

        assert (await client.post("/auth/dev-login", json={"email": guest})).status_code == 200

        grant = await db_session.scalar(select(AccessGrant))
        assert grant is not None
        removed = await client.delete(
            f"/admin/access-grants/{grant.id}", headers=_admin_headers(client)
        )
        assert removed.status_code == 204

    actions = list(await db_session.scalars(select(AdminAuditEntry.action)))
    assert sorted(actions) == ["access.granted", "access.revoked"]


async def test_approving_a_waitlist_request_grants_access(
    api: AsyncClient, db_session: AsyncSession, admin_user: User
) -> None:
    request = WaitlistRequest(
        name="Lale", email="lale@example.com", wants="ads", company="", locale="az", ip_hash="x"
    )
    db_session.add(request)
    await db_session.flush()
    assert await _admin_login(api) == 200

    listed = await api.get("/admin/waitlist", params={"status": "pending"})
    assert [item["email"] for item in listed.json()] == ["lale@example.com"]
    approved = await api.post(f"/admin/waitlist/{request.id}/approve", headers=_admin_headers(api))

    assert approved.status_code == 204
    assert request.status is WaitlistStatus.approved
    assert await db_session.scalar(select(AccessGrant.email)) == "lale@example.com"
    actions = set(await db_session.scalars(select(AdminAuditEntry.action)))
    assert actions == {"access.granted", "waitlist.approved"}


# --- Jobs and costs ------------------------------------------------------------------------------


async def test_an_admin_cancels_any_users_queued_job_with_an_audit_entry(
    api: AsyncClient, db_session: AsyncSession, admin_user: User, member: User
) -> None:
    project = make_project()
    project.owner_id = member.id
    db_session.add(project)
    await db_session.flush()
    job = Job(
        job_type=JobType.render_video,
        status=JobStatus.queued,
        owner_id=member.id,
        project_id=project.id,
        payload={},
    )
    db_session.add(job)
    await db_session.flush()
    assert await _admin_login(api) == 200

    listed = await api.get("/admin/jobs", params={"provider": "free"})
    assert [item["id"] for item in listed.json()["jobs"]] == [str(job.id)]
    response = await api.post(f"/admin/jobs/{job.id}/cancel", headers=_admin_headers(api))

    assert response.status_code == 200 and response.json()["status"] == "failed"
    entry = await db_session.scalar(select(AdminAuditEntry))
    assert entry is not None and (entry.action, entry.target_id) == ("job.cancelled", str(job.id))
    assert (await api.get(f"/admin/projects/{project.id}")).json()["owner_email"] == ALLOWED
    missing = await api.get(f"/admin/projects/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_the_costs_csv_never_starts_a_formula(
    api: AsyncClient, db_session: AsyncSession, admin_user: User, member: User
) -> None:
    project = make_project()
    project.owner_id = member.id
    project.title = "=HYPERLINK(1)"
    db_session.add(project)
    await db_session.flush()
    db_session.add(
        GenerationCost(
            owner_id=member.id,
            project_id=project.id,
            job_id=uuid.uuid4(),
            kind=CostKind.video,
            provider="runpod",
            model="wan",
            units={"gpu_seconds": 40},
            cost_usd=Decimal("0.0148"),
        )
    )
    await db_session.flush()
    assert await _admin_login(api) == 200

    csv_body = (await api.get("/admin/costs.csv")).text
    per_video = (await api.get("/admin/costs/per-video")).json()["videos"]

    assert "'=HYPERLINK(1)" in csv_body and ",=HYPERLINK" not in csv_body
    assert per_video[0]["cost_usd"] == "0.0148"


async def test_an_admin_sets_and_resets_a_users_limits_and_counts_their_storage(
    db_session: AsyncSession,
    identity_provider: FakeIdentityProvider,
    admin_user: User,
    member: User,
) -> None:
    """M38 D: limits are audited; an explicit null goes back to the server's default."""
    settings = _admin_settings()
    async with _client(db_session, settings, identity_provider) as admin_client:
        assert await _admin_login(admin_client) == 200
        set_limits = await admin_client.patch(
            f"/admin/users/{member.id}",
            json={"job_concurrency": 4, "storage_quota_bytes": 1000},
            headers=_admin_headers(admin_client),
        )
        reset = await admin_client.patch(
            f"/admin/users/{member.id}",
            json={"job_concurrency": None},
            headers=_admin_headers(admin_client),
        )
        counted = await admin_client.post(
            f"/admin/users/{member.id}/storage/reconcile", headers=_admin_headers(admin_client)
        )

    body = set_limits.json()
    assert (body["job_concurrency"], body["effective_job_concurrency"]) == (4, 4)
    assert body["effective_storage_quota_bytes"] == 1000
    assert reset.json()["job_concurrency"] is None
    # M42: without an override, the Free plan's limit.
    assert reset.json()["effective_job_concurrency"] == 1
    assert reset.json()["storage_quota_bytes"] == 1000
    assert counted.json()["storage_used_bytes"] == 0
    assert counted.json()["storage_is_stale"] is False
    actions = list(await db_session.scalars(select(AdminAuditEntry.action)))
    assert sorted(actions) == ["storage.reconciled", "user.limits", "user.limits"]
