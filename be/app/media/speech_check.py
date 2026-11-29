"""M33: a speech file's transcript compared with the text it should say (pure).

Words are normalised (Unicode NFC, lower case, audio tags and punctuation dropped) and
aligned with difflib. A word missing from the transcript is `skipped`, one only in the
transcript is `extra`, one heard as another is `misread`. Speech that stops before the
text's last two or more words is `is_cut_off`. Flagged when cut off, or when the differing
words reach max(2, 10 % of the text): one misheard name is usually the transcriber, not
the voice.

M36: apostrophes (straight, curly, grave, modifier) and case never count, a difference
whose two sides join into the same letters ("masa üstü" heard as "masaüstü") is none, and
a word the pronunciation list respells counts as the word itself when the transcriber
writes the respelling.
"""

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Final

_AUDIO_TAG: Final = re.compile(r"\[[^\[\]]*\]")
_NOT_WORD: Final = re.compile(r"[\W_]+")
_APOSTROPHES: Final = ("'", "\u2019", "`", "\u02bc")
MIN_FLAGGED_WORDS: Final = 2
FLAGGED_SHARE: Final = 0.10
MIN_CUT_WORDS: Final = 2
# Words kept per list in the stored result.
MAX_LISTED_WORDS: Final = 20


def strip_audio_tags(text: str) -> str:
    """The text without ElevenLabs audio tags such as `[whispers]`."""
    return " ".join(_AUDIO_TAG.sub(" ", text).split())


def normalized_words(text: str) -> list[str]:
    """Lower-case words without tags or punctuation (apostrophes join a word)."""
    plain = unicodedata.normalize("NFC", strip_audio_tags(text)).lower()
    # "İ".lower() is "i" + a combining dot: compare it as "i".
    plain = plain.replace("\u0307", "")
    for apostrophe in _APOSTROPHES:
        plain = plain.replace(apostrophe, "")
    return [word for word in _NOT_WORD.split(plain) if word]


@dataclass(frozen=True)
class SpeechComparison:
    word_count: int
    skipped: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    misread: list[tuple[str, str]] = field(default_factory=list)
    is_cut_off: bool = False
    # M37: a cast member's name heard as another word; not counted (the check mishears
    # names, e.g. a hard K heard soft).
    misheard_names: list[tuple[str, str]] = field(default_factory=list)

    @property
    def differing_count(self) -> int:
        return len(self.skipped) + len(self.extra) + len(self.misread)

    @property
    def is_flagged(self) -> bool:
        limit = max(MIN_FLAGGED_WORDS, math.ceil(self.word_count * FLAGGED_SHARE))
        return self.is_cut_off or self.differing_count >= limit

    def stored(self) -> dict[str, Any]:
        return {
            "word_count": self.word_count,
            "skipped": self.skipped[:MAX_LISTED_WORDS],
            "extra": self.extra[:MAX_LISTED_WORDS],
            "misread": [
                {"expected": expected, "heard": heard}
                for expected, heard in self.misread[:MAX_LISTED_WORDS]
            ],
            "misheard_names": [
                {"expected": expected, "heard": heard}
                for expected, heard in self.misheard_names[:MAX_LISTED_WORDS]
            ],
            "differing_count": self.differing_count,
            "is_cut_off": self.is_cut_off,
            "is_flagged": self.is_flagged,
        }


def _undo_respellings(heard: list[str], respellings: Sequence[tuple[str, str]]) -> list[str]:
    """Each heard run of words equal to a respelling (`say`) becomes the word it respells,
    longest respellings first."""
    rules = sorted(
        (
            (normalized_words(say), normalized_words(word))
            for word, say in respellings
            if normalized_words(say) and normalized_words(word)
        ),
        key=lambda rule: -len(rule[0]),
    )
    if not rules:
        return heard
    result: list[str] = []
    index = 0
    while index < len(heard):
        for say, word in rules:
            if heard[index : index + len(say)] == say:
                result += word
                index += len(say)
                break
        else:
            result.append(heard[index])
            index += 1
    return result


def _is_name(word: str, names: set[str]) -> bool:
    """`word` is a name, or a name with a suffix ("Kamanın")."""
    return any(word.startswith(name) for name in names)


def compare_speech(
    expected_text: str,
    transcript: str,
    respellings: Sequence[tuple[str, str]] = (),
    names: Sequence[str] = (),
) -> SpeechComparison:
    """`respellings`: the pronunciation list's `(word, say)` pairs (M36). `names` (M37):
    the cast's and recurring subjects' names, whose misreadings are not counted."""
    name_words = {word for name in names for word in normalized_words(name) if len(word) > 1}
    expected = normalized_words(expected_text)
    heard = _undo_respellings(normalized_words(transcript), respellings)
    skipped: list[str] = []
    extra: list[str] = []
    misread: list[tuple[str, str]] = []
    matcher = SequenceMatcher(None, expected, heard, autojunk=False)
    last_expected_end = last_heard_end = 0
    for operation, i1, i2, j1, j2 in matcher.get_opcodes():
        if operation == "equal":
            last_expected_end, last_heard_end = i2, j2
        elif operation == "delete":
            skipped += expected[i1:i2]
        elif operation == "insert":
            extra += heard[j1:j2]
        elif "".join(expected[i1:i2]) == "".join(heard[j1:j2]):
            # The same letters split differently ("masa üstü" / "masaüstü").
            last_expected_end, last_heard_end = i2, j2
        else:
            pairs = min(i2 - i1, j2 - j1)
            misread += list(zip(expected[i1 : i1 + pairs], heard[j1 : j1 + pairs], strict=True))
            skipped += expected[i1 + pairs : i2]
            extra += heard[j1 + pairs : j2]
    # Nothing heard after the last matching word while the text goes on.
    trailing = len(expected) - last_expected_end
    is_cut_off = trailing >= MIN_CUT_WORDS and last_heard_end == len(heard)
    misheard_names = [pair for pair in misread if _is_name(pair[0], name_words)]
    return SpeechComparison(
        word_count=len(expected),
        skipped=skipped,
        extra=extra,
        misread=[pair for pair in misread if pair not in misheard_names],
        is_cut_off=is_cut_off,
        misheard_names=misheard_names,
    )
