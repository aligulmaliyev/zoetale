"""M50: one function per email kind: its data in, subject + preheader + HTML + text out
(pure). Wording is the design canvas's; where a canvas sentence would not be true of the
product, it is changed (`plans/milestones/M50/M50-decisions.md` D6)."""

import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, assert_never

from app.db.enums import EmailKind
from app.email.badges import category_of, pill_of, theme_of
from app.email.layout import (
    Block,
    Button,
    CodeBox,
    CreditAmount,
    Frame,
    GiftHero,
    Heading,
    Note,
    Paragraph,
    Row,
    Rows,
    SectionLabel,
    Strong,
    StrongCredits,
    Text,
    VideoStill,
    format_credits,
    render_html,
    render_text,
)


@dataclass(frozen=True)
class RenderedEmail:
    kind: EmailKind
    subject: str
    preheader: str
    html: str
    text: str


# --- Formatting (pure) ---------------------------------------------------------------------


def format_length(duration_ms: int) -> str:
    """1:42, or 1:02:05 past an hour."""
    seconds = max(0, round(duration_ms / 1000))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def format_size(size_bytes: int) -> str:
    units = ("bytes", "KB", "MB", "GB", "TB")
    value = float(max(size_bytes, 0))
    unit = 0
    while value >= 1024 and unit < len(units) - 1:
        value /= 1024
        unit += 1
    if unit == 0:
        return f"{int(value)} bytes"
    return f"{value:.1f} {units[unit]}" if value < 10 else f"{value:.0f} {units[unit]}"


def format_day(day: date) -> str:
    """22 Nov 2026."""
    return f"{day.day} {day.strftime('%b')} {day.year}"


def format_day_time(moment: datetime) -> str:
    """23 Nov, 14:20."""
    return f"{moment.day} {moment.strftime('%b')}, {moment.strftime('%H:%M')}"


def format_usd(amount: Decimal | float) -> str:
    return f"${Decimal(str(amount)).quantize(Decimal('0.01')):,}"


def format_percent(value: float) -> str:
    return f"{math.floor(value + 0.5)} %"


def _count(number: int, singular: str, plural: str | None = None) -> str:
    return f"{number} {singular if number == 1 else (plural or singular + 's')}"


def _list_numbers(numbers: tuple[int, ...]) -> str:
    """2, 4 and 7."""
    texts = [str(number) for number in numbers]
    return texts[0] if len(texts) == 1 else ", ".join(texts[:-1]) + " and " + texts[-1]


# --- Data ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class WelcomeData:
    first_name: str | None
    studio_url: str


@dataclass(frozen=True)
class VideoReadyData:
    title: str
    duration_ms: int
    aspect_ratio: str
    resolution: str
    # Scenes of a video, episodes of a compilation.
    part_count: int
    is_compilation: bool
    url: str


@dataclass(frozen=True)
class ExportReadyData:
    series_title: str
    episode_count: int
    size_bytes: int
    # UTC: the reader's time zone is not known.
    expires_at: datetime
    hours_kept: int
    url: str


@dataclass(frozen=True)
class WorkPausedData:
    project_title: str
    clip_count: int
    credits_needed: int
    balance: int
    url: str


Work = Literal["clip", "image", "voiceover", "script", "design", "step"]


@dataclass(frozen=True)
class CreditsReturnedData:
    # A project's or a series' title.
    title: str
    work: Work
    # Scene numbers (1-based), empty for work without a scene (a script, a design).
    scene_numbers: tuple[int, ...]
    failed_count: int
    credits: int
    balance: int
    url: str


@dataclass(frozen=True)
class CreditsGiftedData:
    credits: int
    balance: int
    url: str


@dataclass(frozen=True)
class CreditsRemovedData:
    """M52: a refund took back unused credits."""

    credits: int
    # The refunded plan's or pack's name (English).
    item: str
    is_pack: bool
    refunded_usd: Decimal
    balance: int
    url: str


@dataclass(frozen=True)
class BalanceLowData:
    balance: int
    last_top_up: date | None
    url: str


@dataclass(frozen=True)
class AccountDeletedData:
    # M51: an admin closed the account (not the user).
    by_admin: bool = False


@dataclass(frozen=True)
class BackupLine:
    """The backup script's last run (Baku time), or nothing known."""

    is_ok: bool | None
    at: datetime | None


@dataclass(frozen=True)
class AdminDigestData:
    day: date
    new_users: int
    active_users: int
    videos_rendered: int
    clips_generated: int
    credits_spent: int
    gemini_usd: Decimal
    runpod_usd: Decimal
    elevenlabs_usd: Decimal
    runpod_balance_usd: Decimal | None
    failed_jobs: int
    disk_percent: float | None
    backup: BackupLine
    url: str


AlertKind = Literal[
    "disk_critical", "runpod_balance_low", "failed_jobs_spike", "backup_failed", "backup_missing"
]


@dataclass(frozen=True)
class AdminAlertData:
    alert: AlertKind
    # The facts the alert names, already written for people (Baku time for times).
    facts: tuple[tuple[str, str], ...]
    # A number the subject names (percent, dollars, jobs) or "".
    headline: str
    # A technical line (the backup's step and exit code, the last job error) or "".
    detail: str
    url: str


EmailData = (
    WelcomeData
    | VideoReadyData
    | ExportReadyData
    | WorkPausedData
    | CreditsReturnedData
    | CreditsGiftedData
    | CreditsRemovedData
    | BalanceLowData
    | AccountDeletedData
    | AdminDigestData
    | AdminAlertData
)


@dataclass(frozen=True)
class _Content:
    subject: str
    preheader: str
    blocks: tuple[Block, ...]


# --- The emails ----------------------------------------------------------------------------


def _welcome(data: WelcomeData) -> _Content:
    name = (data.first_name or "").strip()
    return _Content(
        subject="Welcome to Zoetale",
        preheader="Your studio is ready. Here is how to make your first video.",
        blocks=(
            Heading(f"Welcome to Zoetale, {name}" if name else "Welcome to Zoetale"),
            Paragraph(
                (
                    "Your studio is ready. Bring a topic, a brief or your own script, and "
                    "Zoetale writes the scenes, draws them, gives them voices and animates "
                    "every shot.",
                ),
                margin="0 0 16px",
            ),
            Paragraph(("Your first video takes three steps:",)),
            Rows(
                (
                    Row("1 · Write", ("Topic or script → scenes",)),
                    Row("2 · Shape", ("Images, voices, clips",)),
                    Row("3 · Render", ("One finished video",)),
                )
            ),
            Note(
                (
                    "Every paid step shows its price in ",
                    CreditAmount(None),
                    " before it starts. Nothing is charged until you approve it.",
                )
            ),
            Button("Start your first video", data.studio_url),
        ),
    )


def _video_ready(data: VideoReadyData) -> _Content:
    length = format_length(data.duration_ms)
    video_format = f"{data.aspect_ratio} · {data.resolution}"
    if data.is_compilation:
        next_step = "Watch it, then approve it."
        lead: Text = (Strong(data.title), " finished rendering. Watch it, then approve it.")
        count_row = Row("Episodes", (str(data.part_count),))
    else:
        next_step = "Watch it, then approve or change any scene."
        lead = (
            Strong(data.title),
            " finished rendering. Watch it, then approve it or change any scene.",
        )
        count_row = Row("Scenes", (str(data.part_count),))
    return _Content(
        subject=f"Your video is ready: {data.title}",
        preheader=f"{length} · {video_format}. {next_step}",
        blocks=(
            Heading("Your video is ready"),
            Paragraph(lead),
            VideoStill(data.url, length),
            Rows((Row("Length", (length,)), Row("Format", (video_format,)), count_row)),
            Button("Watch the video", data.url),
        ),
    )


def _export_ready(data: ExportReadyData) -> _Content:
    episodes = _count(data.episode_count, "episode")
    return _Content(
        subject=f"Your export is ready: {data.series_title}",
        preheader=(f"{episodes} in one ZIP. The link works for {_count(data.hours_kept, 'hour')}."),
        blocks=(
            Heading("Your export is ready"),
            Paragraph(
                (
                    "Every completed episode of ",
                    Strong(data.series_title),
                    " is in one ZIP, each video with its subtitles.",
                )
            ),
            Rows(
                (
                    Row("Episodes", (str(data.episode_count),)),
                    Row("Size", (format_size(data.size_bytes),)),
                    Row("Link works until", (f"{format_day_time(data.expires_at)} UTC",)),
                )
            ),
            Note(
                (
                    "After that the file is deleted. You can export again any time from the "
                    "Export tab.",
                )
            ),
            Button("Download the ZIP", data.url),
        ),
    )


def _work_paused(data: WorkPausedData) -> _Content:
    is_one = data.clip_count == 1
    clips = _count(data.clip_count, "clip")
    return _Content(
        subject=(
            "Your clip is paused: not enough credits"
            if is_one
            else "Your clips are paused: not enough credits"
        ),
        # Changed from the canvas: a skipped clip does not start by itself later.
        preheader=(
            f"{clips} {'is' if is_one else 'are'} waiting. Add credits, then start "
            f"{'it' if is_one else 'them'} from the Animation page."
        ),
        blocks=(
            Heading("Your clip is paused" if is_one else "Your clips are paused"),
            Paragraph(
                (
                    f"{clips} of ",
                    Strong(data.project_title),
                    f" {'is' if is_one else 'are'} waiting, because your balance does not "
                    f"cover {'it' if is_one else 'them'}.",
                )
            ),
            Rows(
                (
                    Row("Needed", (CreditAmount(data.credits_needed),)),
                    Row("Your balance", (CreditAmount(data.balance),)),
                )
            ),
            Note(
                (
                    f"Nothing was charged for the {'clip' if is_one else 'clips'} that did not "
                    "start. Finished clips are kept. Once you add credits, start "
                    f"{'it' if is_one else 'them'} from the Animation page.",
                ),
                tone="warning",
            ),
            Button("Add credits", data.url),
        ),
    )


_WORK_PLURALS: dict[Work, str] = {
    "clip": "clips",
    "image": "images",
    "voiceover": "voiceovers",
    "script": "scripts",
    "design": "designs",
    "step": "steps",
}


def _credits_returned(data: CreditsReturnedData) -> _Content:
    count = data.failed_count
    work = data.work if count == 1 else _WORK_PLURALS[data.work]
    failed = f"A {work}" if count == 1 else f"{count} {work}"
    scenes = data.scene_numbers
    if len(scenes) == 1:
        what: Text = (f"Scene {scenes[0]} of ", Strong(data.title), " could not be generated")
        short = f"Scene {scenes[0]} could not be generated."
        again = "You can generate the scene again whenever you like."
        button = f"Open scene {scenes[0]}"
    elif scenes:
        what = (
            f"Scenes {_list_numbers(scenes)} of ",
            Strong(data.title),
            " could not be generated",
        )
        short = f"Scenes {_list_numbers(scenes)} could not be generated."
        again = "You can generate the scenes again whenever you like."
        button = "Open the project"
    else:
        what = (f"{failed} for ", Strong(data.title), " could not be generated")
        short = f"{failed} could not be generated."
        again = "You can generate it again whenever you like."
        button = "Open it"
    return _Content(
        subject=f"{failed} failed on our side. Your credits are back",
        preheader=(f"{short} We returned {format_credits(data.credits)} credits to your balance."),
        blocks=(
            Heading(f"{failed} failed on our side"),
            Paragraph(
                (*what, " because of a problem on our side, not anything you did."),
                margin="0 0 16px",
            ),
            Rows(
                (
                    Row("Returned to your balance", (CreditAmount(data.credits),)),
                    Row("Balance now", (CreditAmount(data.balance),)),
                )
            ),
            Paragraph(
                (f"{again} It will show its price first, as always.",),
                margin="20px 0 0",
                is_muted=True,
            ),
            Button(button, data.url),
        ),
    )


def _credits_gifted(data: CreditsGiftedData) -> _Content:
    amount = format_credits(data.credits)
    return _Content(
        subject=f"You have {amount} credits from Zoetale",
        preheader="They are in your balance now and never expire.",
        blocks=(
            Heading(f"You have {amount} credits"),
            Paragraph(
                (
                    "A gift from the Zoetale team. Gift credits work like any others and "
                    "never expire.",
                )
            ),
            GiftHero(data.credits),
            Rows((Row("Balance now", (CreditAmount(data.balance, size_px=18),)),)),
            Button("Start a video", data.url),
        ),
    )


def _credits_removed(data: CreditsRemovedData) -> _Content:
    amount = format_credits(data.credits)
    if data.is_pack:
        what: Text = ("Your payment for the ", Strong(data.item), " pack was refunded. ")
        removed = "The pack's unused credits were removed from your balance."
        untouched = "Credits you had already used stay used, and gift credits are not affected."
    else:
        what = ("Your payment for the ", Strong(data.item), " plan was refunded. ")
        removed = "The unused credits of that billing period were removed from your balance."
        untouched = (
            "Credits you had already used stay used, and credits from packs and gifts are "
            "not affected."
        )
    return _Content(
        subject="Your refund went through",
        preheader=f"{amount} unused credits were removed from your balance.",
        blocks=(
            Heading("Your refund went through"),
            Paragraph((*what, removed), margin="0 0 16px"),
            Rows(
                (
                    Row("Refunded", (format_usd(data.refunded_usd),)),
                    Row("Credits removed", (CreditAmount(data.credits),)),
                    Row("Balance now", (CreditAmount(data.balance),)),
                )
            ),
            Paragraph((untouched,), margin="20px 0 0", is_muted=True),
            Button("Open Plan & billing", data.url),
        ),
    )


def _balance_low(data: BalanceLowData) -> _Content:
    return _Content(
        subject="Your balance is running low",
        preheader=(
            f"{format_credits(data.balance)} credits left. Add more so your next video does "
            "not stop halfway."
        ),
        blocks=(
            Heading("Your balance is running low"),
            Paragraph(
                (
                    "You have ",
                    StrongCredits(data.balance),
                    " left. Add more so your next video does not stop halfway.",
                )
            ),
            Rows(
                (
                    Row("Balance", (CreditAmount(data.balance),)),
                    Row(
                        "Last top-up",
                        (format_day(data.last_top_up) if data.last_top_up else "None yet",),
                    ),
                )
            ),
            # Changed from the canvas: new work is refused, it does not wait.
            Note(
                (
                    "Clips that are running now will finish. New ones can start once your "
                    "balance covers them.",
                )
            ),
            Button("Add credits", data.url),
        ),
    )


_DELETED_ROWS = Rows(
    (
        Row("Projects and series", ("All",)),
        Row("Videos, images, voices", ("All",)),
        Row("Unused credits", ("Cancelled",)),
    )
)


def _account_deleted(data: AccountDeletedData) -> _Content:
    if data.by_admin:
        # M51: the Zoetale team closed it; the user did not ask.
        return _Content(
            subject="Your Zoetale account is closed",
            preheader="Your projects, series and files are removed. This cannot be undone.",
            blocks=(
                Heading("Your account is closed"),
                Paragraph(("Your account was closed by the Zoetale team. We removed:",)),
                _DELETED_ROWS,
                Note(("Questions: reply to this email.",)),
            ),
        )
    return _Content(
        subject="Your Zoetale account is deleted",
        preheader="Your projects, series and files are removed. This cannot be undone.",
        blocks=(
            Heading("Your account is deleted"),
            Paragraph(("As you asked, your Zoetale account is deleted. We removed:",)),
            _DELETED_ROWS,
            Note(
                (
                    "Did not ask for this? Reply to this email straight away and we will look "
                    "into it.",
                ),
                tone="danger",
            ),
            Paragraph(("Thank you for making stories with us.",), margin="24px 0 0", is_muted=True),
        ),
    )


def _backup_text(backup: BackupLine) -> str:
    if backup.is_ok is None or backup.at is None:
        return "Unknown"
    return f"{'OK' if backup.is_ok else 'Failed'} · {backup.at.strftime('%H:%M')}"


def _admin_digest(data: AdminDigestData) -> _Content:
    spent = data.gemini_usd + data.runpod_usd + data.elevenlabs_usd
    backup = _backup_text(data.backup)
    backup_short = {"Unknown": "Backup unknown."}.get(
        backup, "Backup OK." if data.backup.is_ok else "Backup FAILED."
    )
    money = [
        Row("Credits spent", (format_credits(data.credits_spent),)),
        Row("Gemini cost", (format_usd(data.gemini_usd),)),
        Row("RunPod cost", (format_usd(data.runpod_usd),)),
    ]
    if data.elevenlabs_usd:
        money.append(Row("ElevenLabs cost", (format_usd(data.elevenlabs_usd),)))
    money.append(
        Row(
            "RunPod balance",
            (
                format_usd(data.runpod_balance_usd)
                if data.runpod_balance_usd is not None
                else "Unknown",
            ),
        )
    )
    return _Content(
        subject=f"Zoetale daily · {format_day(data.day)}",
        preheader=(
            f"{_count(data.new_users, 'new user')}, {_count(data.videos_rendered, 'video')}, "
            f"{format_usd(spent)} spent. {backup_short}"
        ),
        blocks=(
            Heading("Yesterday at Zoetale"),
            Paragraph(
                (f"{format_day(data.day)}, 00:00\u201324:00 Baku time.",),
                margin="0 0 20px",
                is_muted=True,
            ),
            SectionLabel("People and work", is_first=True),
            Rows(
                (
                    Row("New users", (str(data.new_users),)),
                    Row("Active users", (str(data.active_users),)),
                    Row("Videos rendered", (str(data.videos_rendered),)),
                    Row("Clips generated", (str(data.clips_generated),)),
                ),
                is_mono=True,
            ),
            SectionLabel("Money"),
            Rows(tuple(money), is_mono=True),
            SectionLabel("Health"),
            Rows(
                (
                    Row("Failed jobs", (str(data.failed_jobs),)),
                    Row(
                        "Disk used",
                        (
                            format_percent(data.disk_percent)
                            if data.disk_percent is not None
                            else "Unknown",
                        ),
                    ),
                    Row("Backup", (backup,)),
                ),
                is_mono=True,
            ),
            Button("Open the admin panel", data.url),
        ),
    )


@dataclass(frozen=True)
class _AlertWords:
    subject: str
    heading: str
    lead: str
    note: str
    button: str


def _alert_words(data: AdminAlertData) -> _AlertWords:
    match data.alert:
        case "disk_critical":
            return _AlertWords(
                subject=f"Disk almost full: {data.headline} used",
                heading="The disk is almost full",
                lead="The server's disk is past its critical level. New work that saves files "
                "is refused until there is room.",
                note="Free up space, or move the media to R2, before the disk fills up.",
                button="Open the admin panel",
            )
        case "runpod_balance_low":
            return _AlertWords(
                subject=f"RunPod balance low: {data.headline}",
                heading="The RunPod balance is low",
                lead="AI clips, lip-sync and generated sound stop when the RunPod balance "
                "runs out.",
                note="Top up the RunPod account before it reaches zero.",
                button="Open the admin panel",
            )
        case "failed_jobs_spike":
            return _AlertWords(
                subject=f"{data.headline} jobs failed in the last hour",
                heading="Many jobs are failing",
                lead=f"{data.headline} jobs failed in the last hour. The users were not "
                "charged for them.",
                note="Check the providers and the last errors on the Jobs page.",
                button="Open the jobs",
            )
        case "backup_failed":
            return _AlertWords(
                subject="Backup failed: prod database",
                heading="Backup failed",
                lead=(
                    "Tonight's backup of the prod database did not reach R2."
                    if data.headline == "Upload to R2"
                    else "Tonight's backup of the prod database did not finish."
                ),
                note="Until it is fixed, a lost disk would lose today's data. Check the "
                "backup key first.",
                button="Open the logs",
            )
        case "backup_missing":
            return _AlertWords(
                subject="No backup in the last 26 hours",
                heading="No recent backup",
                lead="No backup of the prod database has finished in the last 26 hours.",
                note="Until it is fixed, a lost disk would lose today's data. Check the "
                "backup cron and its log first.",
                button="Open the logs",
            )
        case _:
            assert_never(data.alert)


def _admin_alert(data: AdminAlertData) -> _Content:
    words = _alert_words(data)
    facts = "; ".join(f"{label} {value}" for label, value in data.facts[:2])
    blocks: list[Block] = [
        Heading(words.heading),
        Paragraph((words.lead,)),
        Rows(tuple(Row(label, (value,)) for label, value in data.facts)),
    ]
    if data.detail:
        blocks.append(CodeBox(data.detail))
    blocks.append(Note((words.note,), tone="danger"))
    blocks.append(Button(words.button, data.url))
    return _Content(
        subject=words.subject,
        preheader=f"{words.lead} {facts}.".strip() if facts else words.lead,
        blocks=tuple(blocks),
    )


def kind_of(data: EmailData) -> EmailKind:
    match data:
        case WelcomeData():
            return EmailKind.welcome
        case VideoReadyData():
            return EmailKind.video_ready
        case ExportReadyData():
            return EmailKind.export_ready
        case WorkPausedData():
            return EmailKind.work_paused
        case CreditsReturnedData():
            return EmailKind.credits_returned
        case CreditsGiftedData():
            return EmailKind.credits_gifted
        case CreditsRemovedData():
            return EmailKind.credits_removed
        case BalanceLowData():
            return EmailKind.balance_low
        case AccountDeletedData():
            return EmailKind.account_deleted
        case AdminDigestData():
            return EmailKind.admin_digest
        case AdminAlertData():
            return EmailKind.admin_alert
        case _:
            assert_never(data)


def _content(data: EmailData) -> _Content:
    match data:
        case WelcomeData():
            return _welcome(data)
        case VideoReadyData():
            return _video_ready(data)
        case ExportReadyData():
            return _export_ready(data)
        case WorkPausedData():
            return _work_paused(data)
        case CreditsReturnedData():
            return _credits_returned(data)
        case CreditsGiftedData():
            return _credits_gifted(data)
        case CreditsRemovedData():
            return _credits_removed(data)
        case BalanceLowData():
            return _balance_low(data)
        case AccountDeletedData():
            return _account_deleted(data)
        case AdminDigestData():
            return _admin_digest(data)
        case AdminAlertData():
            return _admin_alert(data)
        case _:
            assert_never(data)


def render_email(data: EmailData, frame: Frame, *, subject_prefix: str = "") -> RenderedEmail:
    kind = kind_of(data)
    content = _content(data)
    subject = subject_prefix + content.subject
    return RenderedEmail(
        kind=kind,
        subject=subject,
        preheader=content.preheader,
        html=render_html(
            subject=subject,
            preheader=content.preheader,
            theme=theme_of(category_of(kind)),
            pill=pill_of(kind),
            blocks=content.blocks,
            frame=frame,
        ),
        text=render_text(blocks=content.blocks, frame=frame),
    )
