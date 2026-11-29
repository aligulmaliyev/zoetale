"""The Gemini terms a user acknowledges before saving a key (CLAUDE.md §5 "Gemini key"),
and (M52) the likeness consent every upload of a person's photo needs.

The text lives in `gemini_terms.md` next to this file. Changing the text means a new
`GEMINI_TERMS_VERSION`: every user is asked again before they can save or replace a key,
and the version they acknowledged is recorded with each acknowledgement. The text is a
draft until a lawyer has reviewed it (required before any public release).
"""

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from app.errors import InvalidInputError

GEMINI_TERMS_VERSION = "2026-11-21"
_TEXT_PATH = Path(__file__).resolve().parent / "gemini_terms.md"


@lru_cache(maxsize=1)
def gemini_terms_text() -> str:
    return _TEXT_PATH.read_text(encoding="utf-8")


# M52: the checkbox on every upload of a picture that can show a person (a character's
# photos, a scene's own image): Paddle's acceptable use policy, like ours, forbids making
# content with a person's likeness without their explicit consent.
LIKENESS_CONSENT_TEXT = (
    "I have the permission of every person in these photos to use their likeness."
)


def require_likeness_consent(is_given: bool) -> datetime:
    """The time the consent was given, recorded on the upload; 422 without it (nothing is
    stored then)."""
    if not is_given:
        raise InvalidInputError(
            f"Confirm the consent before uploading: {LIKENESS_CONSENT_TEXT}",
            {"reason": "likeness_consent_required", "field": "likeness_consent"},
        )
    return datetime.now(UTC)
