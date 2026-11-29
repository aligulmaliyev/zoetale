"""M33 Q7: why the user regenerated something (`services/regenerate_reasons.py`)."""

from pydantic import BaseModel, Field

from app.db.enums import RegenerateReasonCode
from app.services.regenerate_reasons import MAX_REASON_NOTE_LENGTH, RegenerateReason


class RegenerateReasonBody(BaseModel):
    code: RegenerateReasonCode = Field(
        description="Image: hands, face, other. Speech: voice, pronunciation, other. "
        "Clip: hands, face, wrong_motion, other (422 otherwise)."
    )
    note: str = Field(default="", max_length=MAX_REASON_NOTE_LENGTH)

    def to_reason(self) -> RegenerateReason:
        return RegenerateReason(code=self.code, note=self.note.strip())


def reason_of(body: RegenerateReasonBody | None) -> RegenerateReason | None:
    return body.to_reason() if body is not None else None


class SpeechRegenerate(BaseModel):
    """A scene's or a line's speech spoken again (M33: optionally with a reason)."""

    reason: RegenerateReasonBody | None = None


class RegenerationCountRead(BaseModel):
    code: RegenerateReasonCode
    count: int


class RegenerationCountList(BaseModel):
    """How often the user regenerated with each reason, most frequent first."""

    reasons: list[RegenerationCountRead]
    total: int
