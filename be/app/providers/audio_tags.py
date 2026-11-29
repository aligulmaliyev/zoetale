"""ElevenLabs audio tags (M28, pure).

Eleven v3 takes no free-text style; it takes inline tags such as `[whispers]` before the
words they change. A style reaches it as one string (CLAUDE.md §8 "Stage 3"): explicit tags
(`[whispers] [excited]`, a dialogue line's `audio_tags`) come first, then the free text of
the narration style, the character's voice style, and the line's own style, which a small
fixed keyword table maps to tags. At most `MAX_AUDIO_TAGS` are sent; Gemini never sees them.
"""

import re
from collections.abc import Iterable

from app.db.enums import MAX_AUDIO_TAGS, AudioTag

_EXPLICIT_TAG = re.compile(r"\[([^\[\]]+)\]")
# English word beginnings (regular expressions), in no particular order: tags follow the
# text's order.
_KEYWORD_TAGS: tuple[tuple[str, AudioTag], ...] = (
    ("whisper", AudioTag.whispers),
    ("hushed", AudioTag.whispers),
    ("laugh", AudioTag.laughs),
    ("giggl", AudioTag.laughs),
    (r"sigh(?:s|ing|ed)?\b", AudioTag.sighs),
    ("weary", AudioTag.sighs),
    ("exhal", AudioTag.exhales),
    ("sarcas", AudioTag.sarcastic),
    ("ironic", AudioTag.sarcastic),
    ("curious", AudioTag.curious),
    ("inquisitive", AudioTag.curious),
    ("excit", AudioTag.excited),
    ("energetic", AudioTag.excited),
    ("enthusias", AudioTag.excited),
    ("thrilled", AudioTag.excited),
    ("crying", AudioTag.crying),
    ("tearful", AudioTag.crying),
    ("sobbing", AudioTag.crying),
    ("mischiev", AudioTag.mischievously),
    ("playful", AudioTag.mischievously),
    ("cheeky", AudioTag.mischievously),
    ("teasing", AudioTag.mischievously),
)
_KEYWORD_PATTERNS = tuple(
    (re.compile(rf"\b(?:{stem})", re.IGNORECASE), tag) for stem, tag in _KEYWORD_TAGS
)


def style_tags(style: str | None) -> list[AudioTag]:
    """The tags a style asks for: its explicit `[tag]` tokens (known tags only), then the
    keywords of its free text in the order they appear; no repeats, at most two."""
    if not style:
        return []
    found: list[AudioTag] = []
    for match in _EXPLICIT_TAG.finditer(style):
        value = match.group(1).strip().lower()
        if value in AudioTag.__members__:
            found.append(AudioTag(value))
    free_text = _EXPLICIT_TAG.sub(" ", style)
    keyword_hits = sorted(
        (hit.start(), tag)
        for pattern, tag in _KEYWORD_PATTERNS
        if (hit := pattern.search(free_text)) is not None
    )
    found.extend(tag for _, tag in keyword_hits)
    unique: list[AudioTag] = []
    for tag in found:
        if tag not in unique:
            unique.append(tag)
    return unique[:MAX_AUDIO_TAGS]


def tagged_text(text: str, style: str | None) -> str:
    """The text ElevenLabs speaks: its tags first (`[whispers] Hello`)."""
    tags = style_tags(style)
    if not tags:
        return text
    return " ".join(f"[{tag}]" for tag in tags) + " " + text


def tag_prefix(tags: Iterable[str]) -> str:
    """A line's own tags as the start of its style string (`[whispers] [excited]`)."""
    return " ".join(f"[{tag}]" for tag in tags)
