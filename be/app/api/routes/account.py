from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.cookies import clear_session_cookies
from app.api.deps import (
    MasterKeysDep,
    MemberDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    TtsProvidersDep,
)
from app.errors import GoneError
from app.legal.terms import GEMINI_TERMS_VERSION, gemini_terms_text
from app.schemas.account_overview import (
    AccountEventList,
    AccountEventRead,
    AccountJobList,
    AccountJobRead,
    AccountOverviewRead,
    AccountSpendingRead,
)
from app.schemas.auth import (
    AccountDelete,
    ApiKeyChangeRead,
    ApiKeyRead,
    ApiKeyUpdate,
    GeminiTermsAcknowledge,
    GeminiTermsRead,
)
from app.schemas.deletion import (
    CleanupList,
    CleanupRequest,
    CleanupResult,
    StorageRead,
    VoiceSamplesRead,
)
from app.schemas.regenerate import RegenerationCountList, RegenerationCountRead
from app.services import (
    account_overview,
    account_service,
    api_key_service,
    cleanup_service,
    deletion_service,
    storage_usage,
)
from app.services.entitlements import DefaultLimits

router = APIRouter(prefix="/account", tags=["account"])


def _terms(is_acknowledged: bool) -> GeminiTermsRead:
    return GeminiTermsRead(
        version=GEMINI_TERMS_VERSION, text=gemini_terms_text(), is_acknowledged=is_acknowledged
    )


@router.get("/gemini-terms")
async def read_gemini_terms(user: MemberDep) -> GeminiTermsRead:
    """The current Gemini terms and whether the user acknowledged this version."""
    return _terms(api_key_service.has_acknowledged_terms(user))


@router.post("/gemini-terms/acknowledge")
async def acknowledge_gemini_terms(
    body: GeminiTermsAcknowledge, user: MemberDep, session: SessionDep
) -> GeminiTermsRead:
    """Acknowledge the current version (409 for an older one)."""
    await api_key_service.acknowledge_terms(session, user, body.version)
    return _terms(True)


@router.get("/api-key")
async def read_api_key(
    user: MemberDep, session: SessionDep, master_keys: MasterKeysDep
) -> ApiKeyRead:
    """Whether the user has a key, and its last four characters (never the key)."""
    key = await api_key_service.active_key(session, user.id)
    return ApiKeyRead.from_model(key, can_store_keys=master_keys is not None)


@router.put("/api-key")
async def save_api_key(body: ApiKeyUpdate, user: MemberDep) -> ApiKeyChangeRead:
    """M42: 410 `gone`. The platform pays for every user's work; a user's own key is no
    longer stored (an old one can still be removed with DELETE)."""
    raise GoneError(
        "Your own Gemini key is no longer needed: Zoetale pays for generations with credits.",
        {"reason": "user_keys_retired"},
    )


@router.delete("/api-key")
async def delete_api_key(
    user: MemberDep,
    session: SessionDep,
    master_keys: MasterKeysDep,
    tts_providers: TtsProvidersDep,
) -> ApiKeyChangeRead:
    """Remove the user's key (409 while generations paid with it are running). Characters
    and narrators speaking with voices designed with it get default voices."""
    change = await api_key_service.delete_key(session, user, tts_providers=tts_providers)
    return ApiKeyChangeRead.from_change(change, can_store_keys=master_keys is not None)


@router.delete("", status_code=status.HTTP_202_ACCEPTED)
async def delete_account(
    body: AccountDelete,
    response: Response,
    user: MemberDep,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
) -> None:
    """Delete the account: the user's series, episodes, narration projects, and files go
    now, every session ends, and the rest (designed voices on Google with the user's key,
    then the key and the remaining records) is removed in the background. 422 unless
    `confirm_email` is the user's email; 409 while any of their jobs is running."""
    await account_service.delete_account(session, user, body.confirm_email, storage=storage)
    clear_session_cookies(response, settings)


# --- Account-wide views (read-only, the signed-in user's rows only) --------------------------


@router.get("/jobs")
async def list_account_jobs(
    user: MemberDep,
    session: SessionDep,
    status_filter: Annotated[
        account_overview.JobListKind,
        Query(
            alias="status",
            description="`active`: queued and running; `recent`: the last 20 finished.",
        ),
    ] = "active",
) -> AccountJobList:
    """Every job of the user (any project, series, or account work) with its project or
    series, held reservation, queue position, and estimated time left."""
    jobs = await account_overview.list_jobs(session, user.id, status_filter)
    return AccountJobList(jobs=[AccountJobRead.from_job(job) for job in jobs])


@router.get("/spending")
async def read_account_spending(
    user: MemberDep,
    session: SessionDep,
    months: Annotated[int, Query(ge=1, le=24, description="Calendar months (UTC).")] = 6,
) -> AccountSpendingRead:
    """What the user's paid generations cost in the last `months` calendar months, by
    kind; calls with an unknown price are named, never counted as $0."""
    spending = await account_overview.monthly_spending(session, user.id, months=months)
    return AccountSpendingRead.from_spending(spending)


@router.get("/regenerations")
async def read_regenerations(user: MemberDep, session: SessionDep) -> RegenerationCountList:
    """M33: how often the user regenerated with each reason, most frequent first."""
    counts = await account_overview.regeneration_counts(session, user.id)
    return RegenerationCountList(
        reasons=[RegenerationCountRead(code=code, count=count) for code, count in counts],
        total=sum(count for _, count in counts),
    )


@router.get("/overview")
async def read_account_overview(user: MemberDep, session: SessionDep) -> AccountOverviewRead:
    """The Home counts over the user's narration projects and episodes in progress:
    waiting for review, stale (made, then invalidated), failed, and running."""
    return AccountOverviewRead.from_overview(
        await account_overview.overview_counts(session, user.id)
    )


@router.get("/events")
async def list_account_events(
    user: MemberDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AccountEventList:
    """The user's latest events, newest first: jobs that finished and voice
    replacements."""
    events = await account_overview.list_events(session, user.id, limit=limit)
    return AccountEventList(events=[AccountEventRead.from_event(event) for event in events])


# --- M38: storage and free up space ------------------------------------------------------------


@router.get("/storage")
async def read_storage(
    user: MemberDep, session: SessionDep, settings: SettingsDep, storage: StorageDep
) -> StorageRead:
    """The space the user's files take and their quota."""
    state = await storage_usage.storage_state(
        session, storage, user, DefaultLimits.from_settings(settings)
    )
    return StorageRead(
        used_bytes=state.used_bytes,
        limit_bytes=state.limit_bytes,
        reconciled_at=state.reconciled_at,
        is_stale=state.is_stale,
    )


@router.get("/cleanup")
async def list_cleanup(user: MemberDep, session: SessionDep, storage: StorageDep) -> CleanupList:
    """Old versions nobody needs, by project and series, with the space each frees."""
    return await cleanup_service.list_cleanup(session, user.id, storage=storage)


@router.post("/cleanup")
async def run_cleanup(
    body: CleanupRequest, user: MemberDep, session: SessionDep, storage: StorageDep
) -> CleanupResult:
    """Delete the chosen old versions that are still unprotected (decided again now)."""
    return await cleanup_service.delete_versions(session, user.id, body.items, storage=storage)


@router.get("/voice-samples")
async def read_voice_samples(user: MemberDep, storage: StorageDep) -> VoiceSamplesRead:
    """The space the user's stored voice samples take."""
    return VoiceSamplesRead(bytes=await deletion_service.voice_samples_bytes(storage, user.id))


@router.delete("/voice-samples", status_code=status.HTTP_204_NO_CONTENT)
async def delete_voice_samples(user: MemberDep, session: SessionDep, storage: StorageDep) -> None:
    """Delete them; a picker makes a sample again on its next play (409 while one is made)."""
    await deletion_service.delete_voice_samples(session, user.id, storage=storage)
