"""M50: the team's daily summary and alerts (`plans/milestones/M50/M50-decisions.md` D6 to D8).

Queued by the email worker only while `EMAIL_ENABLED=true`, to `ADMIN_ALERT_EMAILS` (or
every active admin when it is empty). The digest is queued once a day from 08:00 Baku time
for the day before, its numbers taken then (a snapshot); an alert at most once per kind in
6 hours. Neither carries a user's address or a project's name.
"""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, assert_never, get_args

from sqlalchemy import func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.enums import CreditEntryKind, EmailKind, JobStatus, JobType, UserRole, UserStatus
from app.db.models.billing import CreditEntry
from app.db.models.email import EmailMessage
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.platform import SignInEvent
from app.db.models.user import User
from app.email.templates import (
    AdminAlertData,
    AdminDigestData,
    AlertKind,
    BackupLine,
    EmailData,
    format_day_time,
    format_percent,
    format_size,
    format_usd,
)
from app.providers.base import RunpodBalance, RunpodBalanceReader
from app.services.backup_status import BackupStatus, read_backup_status
from app.services.disk_usage import read_disk_usage
from app.services.email_service import clean_error, queue_email
from app.services.job_cancel import CANCELLED

logger = logging.getLogger(__name__)

BAKU_OFFSET = timedelta(hours=4)
DIGEST_HOUR_BAKU = 8
ALERT_WINDOW = timedelta(hours=6)
RUNPOD_LOW_BALANCE_USD = Decimal("10")
FAILED_JOBS_SPIKE = 10
FAILED_JOBS_WINDOW = timedelta(hours=1)
BACKUP_MAX_AGE = timedelta(hours=26)
BALANCE_CACHE = timedelta(minutes=15)
_DETAIL_MAX_CHARS = 300


def baku_time(moment: datetime) -> datetime:
    """Baku is UTC+4 all year (no daylight saving time since 2016); naive Baku time."""
    return (moment.astimezone(UTC) + BAKU_OFFSET).replace(tzinfo=None)


def baku_day_window(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), tzinfo=UTC) - BAKU_OFFSET
    return start, start + timedelta(days=1)


class RunpodBalanceCache:
    """The RunPod balance, read at most every 15 minutes (D7)."""

    def __init__(self, reader: RunpodBalanceReader | None) -> None:
        self._reader = reader
        self._value: RunpodBalance | None = None
        self._read_at: datetime | None = None

    async def read(self, now: datetime) -> RunpodBalance | None:
        if self._reader is None:
            return None
        if self._read_at is None or now - self._read_at >= BALANCE_CACHE:
            self._value = await self._reader.read()
            self._read_at = now
        return self._value


async def recipients(session: AsyncSession, settings: Settings) -> list[str]:
    if settings.admin_alert_emails:
        return list(dict.fromkeys(settings.admin_alert_emails))
    addresses = await session.scalars(
        select(User.email)
        .where(
            User.role == UserRole.admin,
            User.status == UserStatus.active,
            User.email.is_not(None),
        )
        .order_by(User.created_at)
    )
    return [address for address in addresses if address]


async def _disk(settings: Settings) -> tuple[float, int] | None:
    try:
        usage = await asyncio.to_thread(read_disk_usage, settings.storage_root)
    except OSError:
        logger.warning("Could not read the disk usage", exc_info=True)
        return None
    return usage.used_percent, usage.free_bytes


def _backup_line(status: BackupStatus | None) -> BackupLine:
    if status is None:
        return BackupLine(is_ok=None, at=None)
    return BackupLine(is_ok=status.is_ok, at=baku_time(status.at))


async def _count(session: AsyncSession, statement: Any) -> int:
    return int(await session.scalar(statement) or 0)


async def digest_numbers(
    session: AsyncSession,
    settings: Settings,
    day: date,
    *,
    balance: RunpodBalance | None,
    admin_url: str,
) -> AdminDigestData:
    start, end = baku_day_window(day)
    signed_in = select(SignInEvent.user_id).where(
        SignInEvent.created_at >= start, SignInEvent.created_at < end
    )
    queued_work = select(Job.owner_id).where(Job.created_at >= start, Job.created_at < end)
    active = union(signed_in, queued_work).subquery()
    finished = (Job.finished_at >= start, Job.finished_at < end)
    # `.all()`: a result has `keys()`, so `dict(result)` would read it as a mapping and fail.
    costs = dict(
        (
            await session.execute(
                select(GenerationCost.provider, func.coalesce(func.sum(GenerationCost.cost_usd), 0))
                .where(GenerationCost.created_at >= start, GenerationCost.created_at < end)
                .group_by(GenerationCost.provider)
            )
        )
        .tuples()
        .all()
    )
    disk = await _disk(settings)
    status = await asyncio.to_thread(read_backup_status, settings.backup_status_path)
    return AdminDigestData(
        day=day,
        new_users=await _count(
            session,
            select(func.count())
            .select_from(User)
            .where(User.created_at >= start, User.created_at < end, User.email.is_not(None)),
        ),
        active_users=await _count(session, select(func.count()).select_from(active)),
        videos_rendered=await _count(
            session,
            select(func.count()).where(
                Job.job_type.in_((JobType.render_video, JobType.render_compilation)),
                Job.status == JobStatus.succeeded,
                *finished,
            ),
        ),
        clips_generated=await _count(
            session,
            select(func.count()).where(
                Job.job_type == JobType.generate_clip,
                Job.status == JobStatus.succeeded,
                *finished,
            ),
        ),
        credits_spent=-await _count(
            session,
            select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
                CreditEntry.kind == CreditEntryKind.charge,
                CreditEntry.created_at >= start,
                CreditEntry.created_at < end,
            ),
        ),
        gemini_usd=Decimal(costs.get("gemini") or 0),
        runpod_usd=Decimal(costs.get("runpod") or 0),
        elevenlabs_usd=Decimal(costs.get("elevenlabs") or 0),
        runpod_balance_usd=(
            Decimal(str(balance.amount_usd)).quantize(Decimal("0.01"))
            if balance is not None
            else None
        ),
        failed_jobs=await _count(
            session,
            select(func.count()).where(
                Job.status == JobStatus.failed,
                func.coalesce(Job.error_message, "") != CANCELLED,
                *finished,
            ),
        ),
        disk_percent=disk[0] if disk is not None else None,
        backup=_backup_line(status),
        url=admin_url,
    )


# --- Payloads (the snapshot on the row) ----------------------------------------------------


def _decimal(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def digest_payload(data: AdminDigestData) -> dict[str, Any]:
    return {
        "day": data.day.isoformat(),
        "new_users": data.new_users,
        "active_users": data.active_users,
        "videos_rendered": data.videos_rendered,
        "clips_generated": data.clips_generated,
        "credits_spent": data.credits_spent,
        "gemini_usd": _decimal(data.gemini_usd),
        "runpod_usd": _decimal(data.runpod_usd),
        "elevenlabs_usd": _decimal(data.elevenlabs_usd),
        "runpod_balance_usd": _decimal(data.runpod_balance_usd),
        "failed_jobs": data.failed_jobs,
        "disk_percent": data.disk_percent,
        "backup_ok": data.backup.is_ok,
        "backup_at": data.backup.at.isoformat() if data.backup.at else None,
        "url": data.url,
    }


def alert_payload(data: AdminAlertData) -> dict[str, Any]:
    return {
        "alert": data.alert,
        "facts": [list(fact) for fact in data.facts],
        "headline": data.headline,
        "detail": data.detail,
        "url": data.url,
    }


def data_from_payload(kind: EmailKind, payload: Mapping[str, Any]) -> EmailData:
    if kind is EmailKind.admin_digest:
        backup_at = payload.get("backup_at")
        balance = payload.get("runpod_balance_usd")
        return AdminDigestData(
            day=date.fromisoformat(str(payload["day"])),
            new_users=int(payload["new_users"]),
            active_users=int(payload["active_users"]),
            videos_rendered=int(payload["videos_rendered"]),
            clips_generated=int(payload["clips_generated"]),
            credits_spent=int(payload["credits_spent"]),
            gemini_usd=Decimal(str(payload["gemini_usd"])),
            runpod_usd=Decimal(str(payload["runpod_usd"])),
            elevenlabs_usd=Decimal(str(payload["elevenlabs_usd"])),
            runpod_balance_usd=Decimal(str(balance)) if balance is not None else None,
            failed_jobs=int(payload["failed_jobs"]),
            disk_percent=(
                float(payload["disk_percent"]) if payload.get("disk_percent") is not None else None
            ),
            backup=BackupLine(
                is_ok=payload.get("backup_ok"),
                at=datetime.fromisoformat(str(backup_at)) if backup_at else None,
            ),
            url=str(payload["url"]),
        )
    if kind is EmailKind.admin_alert:
        alert = str(payload["alert"])
        if alert not in get_args(AlertKind):
            raise ValueError(f"Unknown alert {alert}")
        return AdminAlertData(
            alert=alert,  # type: ignore[arg-type]
            facts=tuple((str(label), str(value)) for label, value in payload.get("facts", [])),
            headline=str(payload.get("headline") or ""),
            detail=str(payload.get("detail") or ""),
            url=str(payload["url"]),
        )
    raise ValueError(f"{kind.value} is not team mail")


# --- Queueing ------------------------------------------------------------------------------


async def queue_digest(
    session: AsyncSession, settings: Settings, now: datetime, balances: RunpodBalanceCache
) -> int:
    """From 08:00 Baku time, yesterday's summary to every recipient, once."""
    local = baku_time(now)
    if local.hour < DIGEST_HOUR_BAKU:
        return 0
    day = local.date() - timedelta(days=1)
    already = await session.scalar(
        select(EmailMessage.id)
        .where(
            EmailMessage.kind == EmailKind.admin_digest,
            EmailMessage.dedupe_key.startswith(f"admin_digest:{day.isoformat()}:"),
        )
        .limit(1)
    )
    addresses = await recipients(session, settings)
    if already is not None or not addresses:
        return 0
    data = await digest_numbers(
        session,
        settings,
        day,
        balance=await balances.read(now),
        admin_url=settings.admin_public_base_url,
    )
    payload = digest_payload(data)
    queued = 0
    for address in addresses:
        if await queue_email(
            session,
            kind=EmailKind.admin_digest,
            to_address=address,
            dedupe_key=f"admin_digest:{day.isoformat()}:{address.lower()}",
            payload=payload,
        ):
            queued += 1
    return queued


@dataclass(frozen=True)
class _Alert:
    alert: AlertKind
    facts: tuple[tuple[str, str], ...]
    headline: str = ""
    detail: str = ""


def _baku_text(moment: datetime | None) -> str:
    return format_day_time(baku_time(moment)) if moment else "Unknown"


def backup_alert(status: BackupStatus | None, now: datetime) -> _Alert | None:
    """Pure: the backup's alert, if any."""
    if status is None:
        return None
    if not status.is_ok:
        step = status.step or "Unknown"
        return _Alert(
            alert="backup_failed",
            facts=(
                ("When", _baku_text(status.at)),
                ("Step", step),
                ("Last good backup", _baku_text(status.last_ok_at)),
            ),
            headline=step,
            detail=status.message,
        )
    if now - status.at > BACKUP_MAX_AGE:
        return _Alert(alert="backup_missing", facts=(("Last good backup", _baku_text(status.at)),))
    return None


async def _failed_jobs_alert(session: AsyncSession, now: datetime) -> _Alert | None:
    recent = (
        Job.status == JobStatus.failed,
        Job.finished_at >= now - FAILED_JOBS_WINDOW,
        func.coalesce(Job.error_message, "") != CANCELLED,
    )
    count = await _count(session, select(func.count()).where(*recent))
    if count < FAILED_JOBS_SPIKE:
        return None
    common = (
        await session.execute(
            select(Job.job_type, func.count())
            .where(*recent)
            .group_by(Job.job_type)
            .order_by(func.count().desc())
            .limit(1)
        )
    ).first()
    last_error = await session.scalar(
        select(Job.error_message).where(*recent).order_by(Job.finished_at.desc()).limit(1)
    )
    facts = [("Failed in the last hour", str(count))]
    if common is not None:
        facts.append(("Most common", f"{common[0].value} ({common[1]})"))
    return _Alert(
        alert="failed_jobs_spike",
        facts=tuple(facts),
        headline=str(count),
        detail=clean_error(last_error or "")[:_DETAIL_MAX_CHARS],
    )


async def find_alerts(
    session: AsyncSession, settings: Settings, now: datetime, balances: RunpodBalanceCache
) -> list[_Alert]:
    alerts: list[_Alert] = []
    disk = await _disk(settings)
    if disk is not None and disk[0] >= settings.disk_critical_percent:
        percent, free_bytes = disk
        alerts.append(
            _Alert(
                alert="disk_critical",
                facts=(("Disk used", format_percent(percent)), ("Free", format_size(free_bytes))),
                headline=format_percent(percent),
            )
        )
    balance = await balances.read(now)
    if (
        balance is not None
        and balance.is_prepaid
        and Decimal(str(balance.amount_usd)) < RUNPOD_LOW_BALANCE_USD
    ):
        amount = format_usd(balance.amount_usd)
        alerts.append(
            _Alert(alert="runpod_balance_low", facts=(("Balance", amount),), headline=amount)
        )
    spike = await _failed_jobs_alert(session, now)
    if spike is not None:
        alerts.append(spike)
    status = await asyncio.to_thread(read_backup_status, settings.backup_status_path)
    backup = backup_alert(status, now)
    if backup is not None:
        alerts.append(backup)
    return alerts


def _alert_url(settings: Settings, alert: AlertKind) -> str:
    base = settings.admin_public_base_url.rstrip("/")
    match alert:
        case "failed_jobs_spike":
            return f"{base}/jobs?status=failed"
        case "disk_critical" | "runpod_balance_low" | "backup_failed" | "backup_missing":
            return base
        case _:
            assert_never(alert)


async def queue_alerts(
    session: AsyncSession, settings: Settings, now: datetime, balances: RunpodBalanceCache
) -> int:
    """Each alert at most once per kind in 6 hours."""
    addresses = await recipients(session, settings)
    if not addresses:
        return 0
    window = int(now.timestamp() // ALERT_WINDOW.total_seconds())
    queued = 0
    for alert in await find_alerts(session, settings, now, balances):
        recent = await session.scalar(
            select(EmailMessage.id)
            .where(
                EmailMessage.kind == EmailKind.admin_alert,
                EmailMessage.payload["alert"].astext == alert.alert,
                EmailMessage.created_at > now - ALERT_WINDOW,
            )
            .limit(1)
        )
        if recent is not None:
            continue
        payload = alert_payload(
            AdminAlertData(
                alert=alert.alert,
                facts=alert.facts,
                headline=alert.headline,
                detail=alert.detail,
                url=_alert_url(settings, alert.alert),
            )
        )
        logger.warning("Admin alert: %s", alert.alert)
        for address in addresses:
            if await queue_email(
                session,
                kind=EmailKind.admin_alert,
                to_address=address,
                dedupe_key=f"admin_alert:{alert.alert}:{window}:{address.lower()}",
                payload=payload,
            ):
                queued += 1
    return queued
