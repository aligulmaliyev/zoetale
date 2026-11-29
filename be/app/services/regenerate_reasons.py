"""M33 Q7: why the user regenerated something (`plans/milestones/M33/M33-decisions.md` 18).

A regenerate request may carry a reason: a code and an optional note. It is kept on the new
version's job payload (`regenerate_reason`). An image or clip regeneration with a reason
adds one correction line to the prompt sent; speech keeps it only (TTS has no correction
input). `GET /account/regenerations` counts them by code.
"""

from dataclasses import dataclass
from typing import Any

from app.db.enums import RegenerateReasonCode as Code
from app.errors import InvalidInputError

MAX_REASON_NOTE_LENGTH = 200
PAYLOAD_KEY = "regenerate_reason"

IMAGE_REASONS = frozenset({Code.hands, Code.face, Code.other})
SPEECH_REASONS = frozenset({Code.voice, Code.pronunciation, Code.other})
CLIP_REASONS = frozenset({Code.hands, Code.face, Code.wrong_motion, Code.other})

# What the image model is told the previous version got wrong.
_IMAGE_PROBLEMS = {
    Code.hands: "malformed hands or fingers",
    Code.face: "a distorted face, or a face that did not match the description",
}
# Wan follows what to do better than what to avoid, so a clip's correction says what to keep.
_CLIP_CORRECTIONS = {
    Code.hands: "Hands keep their shape and five fingers throughout.",
    Code.face: "Every face keeps its shape and look throughout.",
    Code.wrong_motion: "Follow the described motion exactly, and nothing more.",
}


@dataclass(frozen=True)
class RegenerateReason:
    code: Code
    note: str = ""


def check_reason(reason: RegenerateReason | None, allowed: frozenset[Code], what: str) -> None:
    """422 for a reason that does not fit what is regenerated (e.g. `voice` for an image)."""
    if reason is not None and reason.code not in allowed:
        raise InvalidInputError(
            f"`{reason.code}` is not a reason to regenerate {what}.",
            {"code": str(reason.code), "allowed": sorted(str(code) for code in allowed)},
        )


def reason_payload(reason: RegenerateReason | None) -> dict[str, Any]:
    """The job payload entry (nothing without a reason)."""
    if reason is None:
        return {}
    return {PAYLOAD_KEY: {"code": str(reason.code), "note": reason.note}}


def image_correction(reason: RegenerateReason | None) -> str:
    """The line added to an image prompt; empty for `other` without a note."""
    if reason is None:
        return ""
    note = reason.note.strip()
    problem = _IMAGE_PROBLEMS.get(reason.code)
    if problem is None:
        return f"Correction: the previous version was wrong: {note}; avoid it." if note else ""
    line = f"Correction: the previous version had {problem}; avoid it."
    return f"{line} {note}" if note else line


def clip_correction(reason: RegenerateReason | None) -> str:
    """The line added to a clip prompt; empty for `other` without a note."""
    if reason is None:
        return ""
    note = reason.note.strip()
    parts = [_CLIP_CORRECTIONS.get(reason.code, ""), note]
    text = " ".join(part for part in parts if part)
    return f"Correction: {text}" if text else ""


def with_correction(prompt: str | None, correction: str) -> str | None:
    """The prompt with the correction as its last paragraph."""
    if not correction:
        return prompt
    return f"{prompt}\n\n{correction}" if prompt else correction
