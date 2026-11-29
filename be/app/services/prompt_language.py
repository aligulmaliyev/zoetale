"""M34b: image prompts are English (pure).

The image model draws better from English, and words copied from a narration in another
language ("köhnə taxta skamya") are drawn as noise or as text. A word that holds a letter
outside English cannot be English: ə ğ ı ş ç ö ü, Cyrillic, and any other non-ASCII letter
except the accents of English loanwords (café, naïve, piñata). Names may keep their own
letters: the given names and anything in double quotes are skipped.
"""

import re
from collections.abc import Iterable, Sequence

# Accented letters English borrows (café, crème, naïve, entrée, piñata, rôle, æon).
_ENGLISH_ACCENTS = frozenset("áàâäéèêëíìîïóòôúùûñæœ")
# Azerbaijani and Turkish letters: never English, even where a loanword has one.
_NEVER_ENGLISH = frozenset("əğışçöüİ")
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”|„[^“”]*[“”]|«[^»]*»')
_WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")


def _is_foreign_letter(char: str) -> bool:
    if not char.isalpha() or char.isascii():
        return False
    lowered = char.lower()
    return char in _NEVER_ENGLISH or lowered in _NEVER_ENGLISH or lowered not in _ENGLISH_ACCENTS


def non_english_words(text: str, *, names: Iterable[str] = ()) -> list[str]:
    """The words of `text` that cannot be English, each once, in order of appearance.
    Quoted text and `names` (ignoring case) are skipped."""
    unquoted = _QUOTED.sub(" ", text)
    for name in sorted({name.strip() for name in names if name.strip()}, key=len, reverse=True):
        unquoted = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", unquoted, flags=re.IGNORECASE)
    found: list[str] = []
    for match in _WORD.finditer(unquoted):
        word = match.group()
        if any(_is_foreign_letter(char) for char in word) and word not in found:
            found.append(word)
    return found


def flagged_indexes(texts: Sequence[str], *, names: Iterable[str] = ()) -> list[int]:
    """The positions of the texts that hold a non-English word."""
    allowed = list(names)
    return [index for index, text in enumerate(texts) if non_english_words(text, names=allowed)]
