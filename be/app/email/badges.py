"""M50: every email kind's category, pill, and sender (pure). Each `match` is exhaustive,
so a new kind fails the type check until it has all three (the `MailBadge` pattern)."""

from dataclasses import dataclass
from typing import assert_never

from app.db.enums import EmailCategory, EmailKind


@dataclass(frozen=True)
class CategoryTheme:
    bar: str
    pill_background: str
    pill_text: str


def category_of(kind: EmailKind) -> EmailCategory:
    match kind:
        case EmailKind.welcome | EmailKind.account_deleted:
            return EmailCategory.account
        case (
            EmailKind.video_ready
            | EmailKind.export_ready
            | EmailKind.work_paused
            | EmailKind.credits_returned
        ):
            return EmailCategory.studio
        case EmailKind.credits_gifted | EmailKind.balance_low | EmailKind.credits_removed:
            return EmailCategory.credits
        case EmailKind.admin_digest | EmailKind.admin_alert:
            return EmailCategory.team
        case _:
            assert_never(kind)


def pill_of(kind: EmailKind) -> str:
    """The label in the email's top right corner (the canvas)."""
    match kind:
        case EmailKind.welcome | EmailKind.account_deleted:
            return "Account"
        case EmailKind.video_ready:
            return "Render"
        case EmailKind.export_ready:
            return "Export"
        case EmailKind.work_paused:
            return "Paused"
        case EmailKind.credits_returned:
            return "Credits returned"
        case EmailKind.credits_gifted | EmailKind.balance_low | EmailKind.credits_removed:
            return "Credits"
        case EmailKind.admin_digest:
            return "Daily summary"
        case EmailKind.admin_alert:
            return "Alert"
        case _:
            assert_never(kind)


def theme_of(category: EmailCategory) -> CategoryTheme:
    match category:
        case EmailCategory.account:
            return CategoryTheme(bar="#17181C", pill_background="#ECEAE5", pill_text="#17181C")
        case EmailCategory.studio:
            return CategoryTheme(bar="#0F766E", pill_background="#DCF2EF", pill_text="#0B5A54")
        case EmailCategory.credits:
            return CategoryTheme(bar="#C2410C", pill_background="#FFE6DC", pill_text="#9A3412")
        case EmailCategory.team:
            return CategoryTheme(bar="#62666F", pill_background="#F3F1ED", pill_text="#555963")
        case _:
            assert_never(category)


def sender_local_part(category: EmailCategory) -> str:
    match category:
        case EmailCategory.account:
            return "accounts"
        case EmailCategory.studio:
            return "studio"
        case EmailCategory.credits:
            return "billing"
        case EmailCategory.team:
            return "alerts"
        case _:
            assert_never(category)


def can_turn_off(category: EmailCategory) -> bool:
    """Studio and Credits mail can be turned off by its reader (and by
    `EMAIL_ACTIVITY_ENABLED`); Account and Team mail always goes."""
    return category in (EmailCategory.studio, EmailCategory.credits)
