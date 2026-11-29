import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import TtsProviderName, VoiceReplacementReason
from app.schemas.job import JobRead
from app.services.generation_access import UnavailableCode


class VoiceRead(BaseModel):
    short_name: str = Field(description="The voice ID to store as `voice_name`.")
    locale: str
    gender: str | None
    friendly_name: str
    description: str
    sample_url: str | None = Field(
        default=None,
        description="Your stored sample of this prebuilt voice in the requested language "
        "(relative to the API base); null until one was made (`POST /voice-samples`). M28: "
        "an ElevenLabs voice's own free preview, an absolute https URL.",
    )


class VoiceList(BaseModel):
    provider: TtsProviderName
    voices: list[VoiceRead]


class TtsProviderRead(BaseModel):
    name: TtsProviderName
    is_available: bool
    unavailable_reason: str | None
    unavailable_code: UnavailableCode | None = Field(
        default=None,
        description="M31b: `no_api_key` or `engine_not_allowed` for the reasons the "
        "interface translates; null otherwise.",
    )
    is_default: bool = Field(description="Used for new projects that name no provider.")
    is_platform: bool = Field(
        default=False,
        description="M28: paid by the platform (ElevenLabs), not your Gemini key.",
    )


class TtsProviderList(BaseModel):
    providers: list[TtsProviderRead]


class VoiceReplacementRead(BaseModel):
    """A voice the app replaced by itself, shown until dismissed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    series_id: uuid.UUID | None
    project_id: uuid.UUID | None
    character_id: uuid.UUID | None = Field(description="Null for the narrator.")
    character_name: str | None = Field(description="Null for the narrator.")
    previous_voice: str
    new_voice: str
    reason: VoiceReplacementReason
    created_at: datetime


class VoiceReplacementList(BaseModel):
    replacements: list[VoiceReplacementRead]


class VoiceSampleCreate(BaseModel):
    voice_name: str = Field(min_length=1, max_length=64, description="A prebuilt voice.")
    language: str = Field(
        min_length=2, max_length=35, description="BCP 47; the sample is spoken in it."
    )


class VoiceSampleRead(BaseModel):
    """A stored sample (200) or the job making it (202; when it has succeeded, ask again)."""

    voice_name: str
    sample_url: str | None
    job: JobRead | None
