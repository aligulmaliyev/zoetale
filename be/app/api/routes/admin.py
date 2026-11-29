"""M38: the admin panel's API. Every route needs a live admin session on the admin origin
(`require_admin`): anyone else gets 404, as if the route did not exist."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AdminDep, SessionDep, SettingsDep, StorageDep
from app.db.enums import CostKind, JobType, UserStatus, WaitlistStatus
from app.schemas.admin import (
    AccessGrantCreate,
    AccessGrantRead,
    AdminJobList,
    AdminJobRead,
    AdminOverview,
    AdminProjectRead,
    AdminUserDelete,
    AdminUserDetail,
    AdminUserList,
    AdminUserUpdate,
    AuditLog,
    CostList,
    JobProvider,
    JobState,
    VideoCostList,
    WaitlistRead,
)
from app.services import account_service, admin_service
from app.services.admin_service import CostFilter, UserFilter
from app.services.entitlements import DefaultLimits

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/overview")
async def read_overview(
    admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> AdminOverview:
    return await admin_service.overview(session, settings)


def _user_filter(
    q: Annotated[str, Query(max_length=200)] = "",
    plan: Annotated[str | None, Query(max_length=40)] = None,
    user_status: Annotated[UserStatus | None, Query(alias="status")] = None,
    tag: Annotated[str | None, Query(max_length=24)] = None,
    credits_below: Annotated[int | None, Query(ge=0)] = None,
    spent_over_usd: Annotated[Decimal | None, Query(ge=0)] = None,
    signed_up_from: date | None = None,
    signed_up_to: date | None = None,
) -> UserFilter:
    return UserFilter(
        query=q,
        plan_code=plan,
        status=user_status,
        tag=tag,
        credits_below=credits_below,
        spent_over_usd=spent_over_usd,
        signed_up_from=signed_up_from,
        signed_up_to=signed_up_to,
    )


UserFilterDep = Annotated[UserFilter, Depends(_user_filter)]


@router.get("/users")
async def list_users(
    admin: AdminDep,
    session: SessionDep,
    user_filter: UserFilterDep,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserList:
    """M43 B5: filters by plan, status, tag, credits, spending, and sign-up dates."""
    return await admin_service.list_users(session, offset=offset, user_filter=user_filter)


@router.get("/users.csv", response_class=Response)
async def export_users(
    admin: AdminDep, session: SessionDep, user_filter: UserFilterDep
) -> Response:
    return Response(
        content=await admin_service.users_csv(session, user_filter),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="zoetale-users.csv"'},
    )


@router.get("/users/{user_id}")
async def read_user(
    user_id: uuid.UUID, admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> AdminUserDetail:
    return await admin_service.user_detail(
        session, user_id, admin, DefaultLimits.from_settings(settings)
    )


@router.patch("/users/{user_id}")
async def update_user(
    user_id: uuid.UUID,
    body: AdminUserUpdate,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
) -> AdminUserDetail:
    """Enable or disable, change the role (409 for oneself), set or reset the user's
    limits (jobs and video operations at once, storage quota)."""
    return await admin_service.update_user(
        session, user_id, body, admin, DefaultLimits.from_settings(settings)
    )


@router.post("/users/{user_id}/delete", status_code=status.HTTP_202_ACCEPTED)
async def delete_user(
    user_id: uuid.UUID,
    body: AdminUserDelete,
    admin: AdminDep,
    session: SessionDep,
    storage: StorageDep,
) -> None:
    """M51 B: delete the user and all their data, as `DELETE /account` does; the reason is
    kept in the audit log. 422 unless `confirm_email` is their email; 409 for oneself, the
    last active admin, a user already being deleted, and while they have queued or running
    jobs (`details.job_count`)."""
    await account_service.admin_delete_user(session, user_id, body, admin, storage=storage)


@router.post("/users/{user_id}/storage/reconcile")
async def reconcile_storage(
    user_id: uuid.UUID,
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
) -> AdminUserDetail:
    """Count the user's files again now."""
    return await admin_service.reconcile_storage(
        session, user_id, admin, DefaultLimits.from_settings(settings), storage=storage
    )


@router.post("/users/{user_id}/sessions/end", status_code=status.HTTP_204_NO_CONTENT)
async def end_sessions(user_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    """Sign the user out everywhere (app and admin)."""
    await admin_service.end_sessions(session, user_id, admin)


@router.get("/access-grants")
async def list_access_grants(admin: AdminDep, session: SessionDep) -> list[AccessGrantRead]:
    return await admin_service.list_grants(session)


@router.post("/access-grants", status_code=status.HTTP_201_CREATED)
async def add_access_grant(
    body: AccessGrantCreate, admin: AdminDep, session: SessionDep
) -> list[AccessGrantRead]:
    """Let an email sign in (idempotent); answers the whole list."""
    await admin_service.add_grant(session, body.email, body.note, admin)
    return await admin_service.list_grants(session)


@router.delete("/access-grants/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_access_grant(grant_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    await admin_service.remove_grant(session, grant_id, admin)


@router.get("/waitlist")
async def list_waitlist(
    admin: AdminDep,
    session: SessionDep,
    waitlist_status: Annotated[WaitlistStatus | None, Query(alias="status")] = None,
) -> list[WaitlistRead]:
    return await admin_service.list_waitlist(session, waitlist_status)


@router.post("/waitlist/{request_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve_waitlist(request_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    """The email gets an access grant."""
    await admin_service.decide_waitlist(session, request_id, approve=True, actor=admin)


@router.post("/waitlist/{request_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_waitlist(request_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> None:
    await admin_service.decide_waitlist(session, request_id, approve=False, actor=admin)


@router.get("/jobs")
async def list_jobs(
    admin: AdminDep,
    session: SessionDep,
    state: JobState = "active",
    job_type: JobType | None = None,
    provider: JobProvider | None = None,
    user_id: uuid.UUID | None = None,
) -> AdminJobList:
    return AdminJobList(
        jobs=await admin_service.list_jobs(
            session, state=state, job_type=job_type, provider=provider, user_id=user_id
        )
    )


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: uuid.UUID, admin: AdminDep, session: SessionDep) -> AdminJobRead:
    """The M36 cancel rules for any user's queued job (409 while it runs)."""
    return await admin_service.cancel_job(session, job_id, admin)


@router.get("/projects/{project_id}")
async def read_project(
    project_id: uuid.UUID, admin: AdminDep, session: SessionDep
) -> AdminProjectRead:
    """A user's project, read-only."""
    return await admin_service.project_view(session, project_id)


def _cost_filter(
    provider: str | None,
    kind: CostKind | None,
    user_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
) -> CostFilter:
    return CostFilter(
        provider=provider, kind=kind, user_id=user_id, date_from=date_from, date_to=date_to
    )


@router.get("/costs")
async def list_costs(
    admin: AdminDep,
    session: SessionDep,
    provider: str | None = None,
    kind: CostKind | None = None,
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CostList:
    """The ledger (200 rows a page, newest first) with its daily totals."""
    return await admin_service.list_costs(
        session, _cost_filter(provider, kind, user_id, date_from, date_to), offset=offset
    )


@router.get("/costs.csv", response_class=Response)
async def export_costs(
    admin: AdminDep,
    session: SessionDep,
    provider: str | None = None,
    kind: CostKind | None = None,
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    body = await admin_service.costs_csv(
        session, _cost_filter(provider, kind, user_id, date_from, date_to)
    )
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="zoetale-costs.csv"'},
    )


@router.get("/costs/per-video")
async def costs_per_video(
    admin: AdminDep,
    session: SessionDep,
    provider: str | None = None,
    kind: CostKind | None = None,
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> VideoCostList:
    return VideoCostList(
        videos=await admin_service.costs_per_video(
            session, _cost_filter(provider, kind, user_id, date_from, date_to)
        )
    )


@router.get("/audit-log")
async def read_audit_log(admin: AdminDep, session: SessionDep) -> AuditLog:
    return AuditLog(entries=await admin_service.audit_log(session))
