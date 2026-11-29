"""M50: the email frame and its blocks, rendered as HTML and as plain text (pure).

Layout and values come from the design canvas "Zoetale email designs"; the technique from
a proven `MailLayout` pattern: tables only, inline styles only (no `<style>`, no flexbox, no SVG:
Gmail and Outlook drop them), a 600 px card, every value escaped. One list of blocks gives
both the HTML and the plain-text part, so the two never say different things.
"""

import html
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.email.badges import CategoryTheme

PAGE_BACKGROUND = "#F6F5F2"
CARD_BACKGROUND = "#FFFFFF"
BORDER = "#DCD9D2"
TEXT = "#17181C"
MUTED = "#555963"
BUTTON = "#C2410C"
HINT_BACKGROUND = "#F3F1ED"
FONT_BODY = "Inter,-apple-system,'Segoe UI',Roboto,Arial,sans-serif"
FONT_HEADING = "'Space Grotesk',Inter,-apple-system,'Segoe UI',Arial,sans-serif"
FONT_MONO = "'JetBrains Mono',Menlo,Consolas,monospace"
TAGLINE = "Zoetale · Stories that come alive."
LOGO_WIDTH_PX = 114
LOGO_HEIGHT_PX = 28

NoteTone = Literal["neutral", "warning", "danger"]
_NOTE_COLOURS: dict[NoteTone, tuple[str, str]] = {
    "neutral": (HINT_BACKGROUND, MUTED),
    "warning": ("#FFF1D9", "#5C3500"),
    "danger": ("#FDE4E4", "#A12424"),
}


def escape(text: str) -> str:
    return html.escape(text, quote=True)


# --- Inline parts --------------------------------------------------------------------------


@dataclass(frozen=True)
class Strong:
    text: str


@dataclass(frozen=True)
class CreditAmount:
    """The coin and a number (never "$"); without a number, the coin and "credits"."""

    amount: int | None
    size_px: int = 16


@dataclass(frozen=True)
class StrongCredits:
    amount: int


Inline = str | Strong | CreditAmount | StrongCredits
Text = tuple[Inline, ...]


def format_credits(amount: int) -> str:
    return f"{amount:,}"


# --- Blocks --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Heading:
    text: str


@dataclass(frozen=True)
class Paragraph:
    parts: Text
    margin: str = "0 0 8px"
    is_muted: bool = False


@dataclass(frozen=True)
class Row:
    label: str
    value: Text


@dataclass(frozen=True)
class Rows:
    rows: tuple[Row, ...]
    is_mono: bool = False


@dataclass(frozen=True)
class SectionLabel:
    text: str
    is_first: bool = False


@dataclass(frozen=True)
class Note:
    parts: Text
    tone: NoteTone = "neutral"


@dataclass(frozen=True)
class CodeBox:
    text: str


@dataclass(frozen=True)
class Button:
    label: str
    url: str


@dataclass(frozen=True)
class VideoStill:
    """The canvas's video still: media are private (presigned for minutes), so the email
    shows a black frame with a play mark and the length, linked to the video's page."""

    url: str
    length: str


@dataclass(frozen=True)
class GiftHero:
    amount: int


Block = Heading | Paragraph | Rows | SectionLabel | Note | CodeBox | Button | VideoStill | GiftHero


@dataclass(frozen=True)
class Footer:
    """Account and Team mail name the support address; Studio and Credits mail link the
    email settings and the one-click unsubscribe page."""

    support_address: str
    settings_url: str | None = None
    unsubscribe_url: str | None = None


@dataclass(frozen=True)
class Frame:
    """What every email needs besides its own blocks."""

    logo_url: str
    coin_url: str
    footer: Footer


# --- HTML ----------------------------------------------------------------------------------


def _coin(coin_url: str, size_px: int) -> str:
    return (
        f'<img src="{escape(coin_url)}" width="{size_px}" height="{size_px}" alt="" '
        f'style="display:inline-block;width:{size_px}px;height:{size_px}px;border:0;'
        f'outline:none;vertical-align:-3px;margin:0 6px 0 0">'
    )


def _inline_html(part: Inline, coin_url: str) -> str:
    match part:
        case str():
            return escape(part)
        case Strong(text=text):
            return f"<strong>{escape(text)}</strong>"
        case CreditAmount(amount=amount, size_px=size_px):
            label = "credits" if amount is None else format_credits(amount)
            return (
                f'<span style="white-space:nowrap">{_coin(coin_url, size_px)}{escape(label)}</span>'
            )
        case StrongCredits(amount=amount):
            return (
                f'<strong style="white-space:nowrap">{_coin(coin_url, 16)}'
                f"{escape(format_credits(amount))}</strong>"
            )


def _text_html(parts: Text, coin_url: str) -> str:
    return "".join(_inline_html(part, coin_url) for part in parts)


def _table(inner: str, *, style: str = "", width: str = "100%") -> str:
    return (
        f'<table role="presentation" width="{width}" cellpadding="0" cellspacing="0" '
        f'border="0" style="border-collapse:separate;{style}">{inner}</table>'
    )


def _rows_html(block: Rows, coin_url: str) -> str:
    value_style = (
        f"font-family:{FONT_MONO};font-size:14px;font-weight:600;color:{TEXT}"
        if block.is_mono
        else f"font-size:15px;font-weight:600;color:{TEXT}"
    )
    cells = []
    for index, row in enumerate(block.rows):
        separator = f"border-top:1px solid {BORDER};" if index else ""
        cells.append(
            "<tr>"
            f'<td style="{separator}padding:12px 18px;font-size:14px;line-height:1.5;'
            f'color:{MUTED}">{escape(row.label)}</td>'
            f'<td align="right" style="{separator}padding:12px 18px;line-height:1.5;'
            f'text-align:right;{value_style}">{_text_html(row.value, coin_url)}</td>'
            "</tr>"
        )
    return _table(
        "".join(cells),
        style=f"border:1px solid {BORDER};border-radius:10px;margin:8px 0 0",
    )


def _button_html(block: Button) -> str:
    link = (
        f'<a href="{escape(block.url)}" style="display:inline-block;padding:14px 28px;'
        f"font-family:{FONT_BODY};font-size:15px;font-weight:600;line-height:1.2;"
        f'color:#FFFFFF;text-decoration:none;border-radius:10px">{escape(block.label)}</a>'
    )
    return _table(
        f'<tr><td style="background:{BUTTON};border-radius:10px">{link}</td></tr>',
        style="margin:28px 0 0",
        width="auto",
    )


def _video_still_html(block: VideoStill) -> str:
    play = (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'align="center"><tr><td width="64" height="64" align="center" valign="middle" '
        'style="width:64px;height:64px;border-radius:999px;background:#EDEDED;'
        f'font-size:22px;line-height:64px;color:{TEXT}">&#9654;</td></tr></table>'
    )
    length = (
        f'<div style="margin:16px 0 0"><span style="font-family:{FONT_MONO};font-size:12px;'
        'color:#FFFFFF;background:#333333;padding:3px 8px;border-radius:6px">'
        f"{escape(block.length)}</span></div>"
    )
    cell = (
        f'<td height="290" align="center" valign="middle" style="height:290px;'
        'background:#000000;border-radius:16px;text-align:center">'
        f'<a href="{escape(block.url)}" style="display:block;text-decoration:none">'
        f"{play}{length}</a></td>"
    )
    return _table(f"<tr>{cell}</tr>", style="margin:8px 0 0")


def _gift_hero_html(block: GiftHero, coin_url: str) -> str:
    number = (
        f'<img src="{escape(coin_url)}" width="44" height="44" alt="" '
        'style="display:inline-block;width:44px;height:44px;border:0;vertical-align:middle;'
        'margin:0 12px 0 0">'
        f'<span style="font-family:{FONT_HEADING};font-size:44px;line-height:1;'
        'font-weight:600;letter-spacing:-0.02em;color:#9A3412;vertical-align:middle">'
        f"{escape(format_credits(block.amount))}</span>"
    )
    caption = (
        '<div style="margin:10px 0 0;font-size:14px;color:#9A3412">'
        "credits added to your balance</div>"
    )
    return _table(
        '<tr><td align="center" style="background:#FFE6DC;border-radius:16px;'
        f'padding:28px 24px;text-align:center">{number}{caption}</td></tr>',
        style="margin:8px 0 0",
    )


def _block_html(block: Block, coin_url: str) -> str:
    match block:
        case Heading(text=text):
            return (
                f'<h1 style="margin:32px 0 16px;font-family:{FONT_HEADING};font-size:26px;'
                f'line-height:1.25;font-weight:600;letter-spacing:-0.02em;color:{TEXT}">'
                f"{escape(text)}</h1>"
            )
        case Paragraph(parts=parts, margin=margin, is_muted=is_muted):
            size, colour = ("15px", MUTED) if is_muted else ("16px", TEXT)
            return (
                f'<p style="margin:{margin};font-size:{size};line-height:1.6;color:{colour}">'
                f"{_text_html(parts, coin_url)}</p>"
            )
        case Rows():
            return _rows_html(block, coin_url)
        case SectionLabel(text=text, is_first=is_first):
            margin = "0 0 6px" if is_first else "24px 0 6px"
            return (
                f'<div style="margin:{margin};font-size:12px;font-weight:600;'
                f'letter-spacing:0.06em;text-transform:uppercase;color:{MUTED}">'
                f"{escape(text)}</div>"
            )
        case Note(parts=parts, tone=tone):
            background, colour = _NOTE_COLOURS[tone]
            return _table(
                f'<tr><td style="background:{background};border-radius:10px;'
                f'padding:14px 18px;font-size:14px;line-height:1.55;color:{colour}">'
                f"{_text_html(parts, coin_url)}</td></tr>",
                style="margin:20px 0 0",
            )
        case CodeBox(text=text):
            body = "<br>".join(escape(line) for line in text.splitlines()) or "&nbsp;"
            return _table(
                f'<tr><td style="background:{HINT_BACKGROUND};border:1px solid {BORDER};'
                f"border-radius:10px;padding:14px 16px;font-family:{FONT_MONO};"
                f'font-size:13px;line-height:1.55;color:{TEXT}">{body}</td></tr>',
                style="margin:16px 0 0",
            )
        case Button():
            return _button_html(block)
        case VideoStill():
            return _video_still_html(block)
        case GiftHero():
            return _gift_hero_html(block, coin_url)


def _footer_html(footer: Footer) -> str:
    link_style = f"color:{MUTED};text-decoration:underline"
    if footer.settings_url is None:
        address = escape(footer.support_address)
        right = f'<a href="mailto:{address}" style="{link_style}">{address}</a>'
    else:
        right = f'<a href="{escape(footer.settings_url)}" style="{link_style}">Email settings</a>'
    line = _table(
        "<tr>"
        f'<td valign="top" style="font-size:13px;line-height:1.5;color:{MUTED}">'
        f"{escape(TAGLINE)}</td>"
        f'<td align="right" valign="top" style="font-size:13px;line-height:1.5;color:{MUTED};'
        f'text-align:right">{right}</td>'
        "</tr>"
    )
    if footer.settings_url is None:
        return line
    unsubscribe = (
        f'<a href="{escape(footer.unsubscribe_url)}" style="{link_style}">'
        "Unsubscribe from this kind of email</a>."
        if footer.unsubscribe_url
        else "Unsubscribe from this kind of email there."
    )
    reason = (
        f'<div style="margin:10px 0 0;font-size:12px;line-height:1.5;color:{MUTED}">'
        f"You get this email because it is on in your email settings. {unsubscribe}</div>"
    )
    return line + reason


def render_html(
    *,
    subject: str,
    preheader: str,
    theme: CategoryTheme,
    pill: str,
    blocks: Sequence[Block],
    frame: Frame,
) -> str:
    header = _table(
        "<tr>"
        f'<td align="left" valign="middle"><img src="{escape(frame.logo_url)}" '
        f'width="{LOGO_WIDTH_PX}" height="{LOGO_HEIGHT_PX}" alt="Zoetale" '
        f'style="display:block;width:{LOGO_WIDTH_PX}px;height:{LOGO_HEIGHT_PX}px;border:0">'
        "</td>"
        '<td align="right" valign="middle" style="text-align:right">'
        f'<span style="display:inline-block;background:{theme.pill_background};'
        f"color:{theme.pill_text};font-size:13px;font-weight:600;line-height:1.3;"
        f'padding:5px 12px;border-radius:999px;white-space:nowrap">{escape(pill)}</span>'
        "</td></tr>"
    )
    body = "".join(_block_html(block, frame.coin_url) for block in blocks)
    card = _table(
        f'<tr><td height="6" style="height:6px;line-height:6px;font-size:0;'
        f'background:{theme.bar};border-radius:15px 15px 0 0">&nbsp;</td></tr>'
        f'<tr><td style="padding:32px 40px 40px;font-family:{FONT_BODY};font-size:16px;'
        f'line-height:1.6;color:{TEXT}">{header}{body}</td></tr>',
        style=f"background:{CARD_BACKGROUND};border:1px solid {BORDER};border-radius:16px",
    )
    # The preheader: the line an inbox shows after the subject, hidden in the email.
    hidden = (
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;'
        f'line-height:1px;color:{PAGE_BACKGROUND};opacity:0">{escape(preheader)}'
        + "&#847;&zwnj;&nbsp;" * 12
        + "</div>"
    )
    container = _table(
        f"<tr><td>{card}</td></tr>"
        f'<tr><td style="padding:20px 8px 0;font-family:{FONT_BODY}">'
        f"{_footer_html(frame.footer)}</td></tr>",
        style="max-width:600px;width:100%",
    )
    outer = _table(
        f'<tr><td align="center" style="padding:24px 16px 40px">{container}</td></tr>',
        style=f"background:{PAGE_BACKGROUND}",
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light">'
        '<meta name="supported-color-schemes" content="light">'
        f"<title>{escape(subject)}</title></head>"
        f'<body style="margin:0;padding:0;background:{PAGE_BACKGROUND};'
        f'font-family:{FONT_BODY};color:{TEXT}">{hidden}{outer}</body></html>'
    )


# --- Plain text ----------------------------------------------------------------------------


def _inline_text(part: Inline) -> str:
    match part:
        case str():
            return part
        case Strong(text=text):
            return text
        case CreditAmount(amount=amount):
            return "credits" if amount is None else f"{format_credits(amount)} credits"
        case StrongCredits(amount=amount):
            return f"{format_credits(amount)} credits"


def plain(parts: Text) -> str:
    return "".join(_inline_text(part) for part in parts)


def _block_text(block: Block) -> str:
    match block:
        case Heading(text=text):
            return text
        case Paragraph(parts=parts):
            return plain(parts)
        case Rows(rows=rows):
            return "\n".join(f"{row.label}: {plain(row.value)}" for row in rows)
        case SectionLabel(text=text):
            return text.upper()
        case Note(parts=parts):
            return plain(parts)
        case CodeBox(text=text):
            return text
        case Button(label=label, url=url):
            return f"{label}: {url}"
        case VideoStill(url=url, length=length):
            return f"Watch it ({length}): {url}"
        case GiftHero(amount=amount):
            return f"{format_credits(amount)} credits added to your balance"


def render_text(*, blocks: Sequence[Block], frame: Frame) -> str:
    footer = frame.footer
    lines = [_block_text(block) for block in blocks]
    tail = [TAGLINE]
    if footer.settings_url is None:
        tail.append(footer.support_address)
    else:
        tail.append(f"Email settings: {footer.settings_url}")
        tail.append("You get this email because it is on in your email settings.")
        if footer.unsubscribe_url:
            tail.append(f"Unsubscribe from this kind of email: {footer.unsubscribe_url}")
    return "\n\n".join(lines) + "\n\n--\n" + "\n".join(tail) + "\n"
