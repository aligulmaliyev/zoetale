"""M50: the design canvas's sample data for every kind: the admin panel's previews and
"Send a test to me" (pure; nobody's real data)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import assert_never

from app.db.enums import EmailKind
from app.email.templates import (
    AccountDeletedData,
    AdminAlertData,
    AdminDigestData,
    BackupLine,
    BalanceLowData,
    CreditsGiftedData,
    CreditsRemovedData,
    CreditsReturnedData,
    EmailData,
    ExportReadyData,
    VideoReadyData,
    WelcomeData,
    WorkPausedData,
)


def sample_data(kind: EmailKind, *, studio_url: str, admin_url: str) -> EmailData:
    """`studio_url` is the studio's `/app`, `admin_url` the admin panel's root."""
    match kind:
        case EmailKind.welcome:
            return WelcomeData(first_name="Aysel", studio_url=studio_url)
        case EmailKind.video_ready:
            return VideoReadyData(
                title="The lighthouse keeper",
                duration_ms=102_000,
                aspect_ratio="16:9",
                resolution="1080p",
                part_count=12,
                is_compilation=False,
                url=f"{studio_url}/projects",
            )
        case EmailKind.export_ready:
            return ExportReadyData(
                series_title="Mira and the moon",
                episode_count=6,
                size_bytes=1_288_490_189,
                expires_at=datetime(2026, 11, 23, 14, 20, tzinfo=UTC),
                hours_kept=24,
                url=f"{studio_url}/series",
            )
        case EmailKind.work_paused:
            return WorkPausedData(
                project_title="The lighthouse keeper",
                clip_count=4,
                credits_needed=320,
                balance=85,
                url=f"{studio_url}/billing",
            )
        case EmailKind.credits_returned:
            return CreditsReturnedData(
                title="The lighthouse keeper",
                work="clip",
                scene_numbers=(4,),
                failed_count=1,
                credits=48,
                balance=1_240,
                url=f"{studio_url}/projects",
            )
        case EmailKind.credits_gifted:
            return CreditsGiftedData(credits=500, balance=1_240, url=studio_url)
        case EmailKind.credits_removed:
            return CreditsRemovedData(
                credits=900,
                item="Starter",
                is_pack=False,
                refunded_usd=Decimal("12.00"),
                balance=250,
                url=f"{studio_url}/billing",
            )
        case EmailKind.balance_low:
            return BalanceLowData(
                balance=60, last_top_up=date(2026, 11, 2), url=f"{studio_url}/billing"
            )
        case EmailKind.account_deleted:
            return AccountDeletedData()
        case EmailKind.admin_digest:
            return AdminDigestData(
                day=date(2026, 11, 22),
                new_users=3,
                active_users=27,
                videos_rendered=14,
                clips_generated=212,
                credits_spent=18_460,
                gemini_usd=Decimal("41.20"),
                runpod_usd=Decimal("6.85"),
                elevenlabs_usd=Decimal("0"),
                runpod_balance_usd=Decimal("9.92"),
                failed_jobs=2,
                disk_percent=41.0,
                backup=BackupLine(is_ok=True, at=datetime(2026, 11, 22, 3, 45)),
                url=admin_url,
            )
        case EmailKind.admin_alert:
            return AdminAlertData(
                alert="backup_failed",
                facts=(
                    ("When", "22 Nov, 03:45"),
                    ("Step", "Upload to R2"),
                    ("Last good backup", "21 Nov, 03:45"),
                ),
                headline="Upload to R2",
                detail=("rclone: upload to backups-bucket/db failed\nSignatureDoesNotMatch (403)"),
                url=admin_url,
            )
        case _:
            assert_never(kind)
