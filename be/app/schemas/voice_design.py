import uuid
from datetime import datetime, timedelta
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.models.designed_voice import DesignedVoice
from app.services.generation_access import UnavailableCode

DesignPrompt = Annotated[str, Field(min_length=1, max_length=1000)]


class VoiceDesignRequest(BaseModel):
    prompt: DesignPrompt | None = Field(
        default=None,
        description="How the voice should sound. Omitted: built from the character's name, "
        "personality, and look.",
    )


class VoiceCandidateRead(BaseModel):
    """A designed voice waiting for "Use this voice" or "Discard"."""

    id: uuid.UUID
    character_id: uuid.UUID
    voice_id: str
    prompt: str
    sample_url: str | None = Field(
        description="The spoken sample, relative to the API base URL; null until ready."
    )
    created_at: datetime
    expires_at: datetime = Field(description="Released automatically after this if unused.")

    @classmethod
    def from_model(cls, voice: DesignedVoice, *, max_age_days: int) -> "VoiceCandidateRead":
        character_id = voice.character_id
        if character_id is None:
            raise ValueError("A candidate always belongs to a character.")
        return cls(
            id=voice.id,
            character_id=character_id,
            voice_id=voice.voice_id,
            prompt=voice.prompt,
            sample_url=(
                f"/characters/{character_id}/voice/candidates/{voice.id}/sample"
                if voice.sample_path is not None
                else None
            ),
            created_at=voice.created_at,
            expires_at=voice.created_at + timedelta(days=max_age_days),
        )


class VoiceCandidateList(BaseModel):
    candidates: list[VoiceCandidateRead]
    max_open: int = Field(description="At most this many open candidates per character.")


class VoiceDesignStatusRead(BaseModel):
    is_available: bool
    unavailable_reason: str | None
    unavailable_code: UnavailableCode | None = Field(
        default=None,
        description="M31b: `no_api_key` or `engine_not_allowed` for the reasons the "
        "interface translates; null otherwise.",
    )
    stored_count: int = Field(
        description="Designed voices of the app stored on Google now (candidates, voices in "
        "use, and released ones not deleted yet)."
    )
    max_stored_voices: int = Field(description="Google's limit of stored voices per project.")
    max_candidates_per_character: int
    candidate_max_age_days: int
