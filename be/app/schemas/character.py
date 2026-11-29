import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.enums import (
    REFERENCE_VIEW_ORDER,
    CastLook,
    CharacterLikeness,
    CharacterSource,
    CharacterView,
    ContentStatus,
    LibraryLook,
    SpeechPace,
)
from app.db.models.character import Character
from app.db.models.character_photo import CharacterPhoto
from app.db.models.series import Series
from app.schemas.asset import CharacterDesignAssetRead
from app.schemas.job import JobRead
from app.schemas.scene import InvalidationRead
from app.services.library_snapshots import is_library_changed
from app.services.voice_service import TtsProviders

# How `shares_voice_with` names the narrator.
NARRATOR_LABEL = "Narrator"

CharacterName = Annotated[str, Field(min_length=1, max_length=60)]
CharacterText = Annotated[str, Field(max_length=2000)]
VisualDescription = Annotated[str, Field(min_length=1, max_length=2000)]
CharacterVoice = Annotated[
    str,
    Field(min_length=1, max_length=200, description="A voice ID of the series' TTS provider."),
]
VoiceStyle = Annotated[
    str,
    Field(
        max_length=500,
        description="Delivery instruction for every line of the character "
        "(sent to Gemini TTS as the speech style).",
    ),
]


class CharacterPhotoRead(BaseModel):
    """M29: a photo of the character, stored without metadata."""

    id: uuid.UUID
    position: int
    mime_type: str
    file_url: str

    @classmethod
    def from_model(cls, photo: CharacterPhoto) -> "CharacterPhotoRead":
        return cls(
            id=photo.id,
            position=photo.position,
            mime_type=photo.mime_type,
            file_url=f"/characters/{photo.character_id}/photos/{photo.id}/file",
        )


class LibraryCastMemberRead(BaseModel):
    """M34: a library character a narration project's scene images may show (visual only:
    its look, not its voice)."""

    id: uuid.UUID
    series_id: uuid.UUID = Field(description="The owner's character library.")
    name: str
    personality: str
    visual_description: str
    designs: list[CharacterDesignAssetRead] = Field(
        description="The current version of each design view that exists, in the order "
        "main, three_quarter, side, back. Scene images send the approved ones."
    )
    has_approved_main: bool = Field(
        description="Its main design is approved: scenes showing it can get images."
    )
    is_archived: bool
    look: CastLook = Field(
        description="M34b: `project_style` draws its identity in the project's style, "
        "`library` as its library views show it."
    )

    @classmethod
    def from_model(cls, character: Character, *, look: CastLook) -> "LibraryCastMemberRead":
        designs = [
            design
            for view in REFERENCE_VIEW_ORDER
            if (design := character.current_design(view)) is not None
        ]
        main = character.current_design(CharacterView.main)
        return cls(
            id=character.id,
            series_id=character.series_id,
            name=character.name,
            personality=character.personality,
            visual_description=character.visual_description,
            designs=[CharacterDesignAssetRead.from_model(design) for design in designs],
            has_approved_main=main is not None and main.status is ContentStatus.approved,
            is_archived=character.archived_at is not None,
            look=look,
        )


class CharacterRead(BaseModel):
    id: uuid.UUID
    series_id: uuid.UUID
    position: int
    name: str
    personality: str
    visual_description: str
    voice_name: str
    voice_style: str
    speech_pace: SpeechPace = SpeechPace.normal
    likeness: CharacterLikeness | None = Field(
        default=None, description="M37: null = realistic 3D for a character from photos."
    )
    voice_design_prompt: str | None = Field(
        description="The description its current designed voice was made from; null when "
        "the voice was not designed."
    )
    designs: list[CharacterDesignAssetRead] = Field(
        description="The current version of each design view that exists, in the order "
        "main, three_quarter, side, back."
    )
    has_approved_designs: bool = Field(
        description="The main design and every turnaround view are approved."
    )
    is_voice_valid: bool = Field(description="The voice is one of the series' TTS provider.")
    is_ready: bool = Field(
        description="Approved designs and a valid voice of the series' TTS provider. "
        "A ready character can join an episode's cast unless it is archived."
    )
    is_archived: bool = Field(
        description="Archived: stays in the episodes that cast it, cannot join a new cast."
    )
    archived_at: datetime | None
    shares_voice_with: list[str] = Field(
        description="A warning: who else in the series speaks with this voice ('Narrator' "
        "for the narrator, then character names). Allowed when the provider has too few "
        "voices; empty when the voice is its own."
    )
    style_prompt: str | None = Field(
        description="M29: a library character's own style; null in a series (the series' "
        "style applies)."
    )
    source: CharacterSource = Field(description="M29: described, or made from the user's photos.")
    photos: list[CharacterPhotoRead]
    library_character_id: uuid.UUID | None = Field(
        description="M29: the library character this one was copied from (null when not, or "
        "when that library character was deleted)."
    )
    is_library_changed: bool = Field(
        description="M29: the library character's approved views changed since this copy "
        "was made (offer an update)."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(
        cls, character: Character, *, series: Series, tts_providers: TtsProviders
    ) -> "CharacterRead":
        is_voice_valid = tts_providers.provider(series.tts_provider).is_valid_voice(
            character.voice_name
        )
        designs = [
            design
            for view in REFERENCE_VIEW_ORDER
            if (design := character.current_design(view)) is not None
        ]
        has_approved_designs = len(designs) == len(REFERENCE_VIEW_ORDER) and all(
            design.status is ContentStatus.approved for design in designs
        )
        return cls(
            id=character.id,
            series_id=character.series_id,
            position=character.position,
            name=character.name,
            personality=character.personality,
            visual_description=character.visual_description,
            voice_name=character.voice_name,
            voice_style=character.voice_style,
            speech_pace=character.speech_pace,
            likeness=character.likeness,
            voice_design_prompt=character.voice_design_prompt,
            designs=[CharacterDesignAssetRead.from_model(design) for design in designs],
            has_approved_designs=has_approved_designs,
            is_voice_valid=is_voice_valid,
            is_ready=has_approved_designs and is_voice_valid,
            is_archived=character.archived_at is not None,
            archived_at=character.archived_at,
            shares_voice_with=voice_sharers(character, series),
            style_prompt=character.style_prompt,
            source=character.source,
            photos=[CharacterPhotoRead.from_model(photo) for photo in character.photos],
            library_character_id=character.library_character_id,
            is_library_changed=is_library_changed(character, character.library_character),
            created_at=character.created_at,
            updated_at=character.updated_at,
        )


def voice_sharers(character: Character, series: Series) -> list[str]:
    """Who else in the series speaks with the character's voice: the narrator first, then
    the other characters in series order."""
    sharers = [NARRATOR_LABEL] if series.voice_name == character.voice_name else []
    return sharers + [
        other.name
        for other in series.characters
        if other is not character and other.voice_name == character.voice_name
    ]


StylePrompt = Annotated[str, Field(max_length=2000)]


class CharacterCreate(BaseModel):
    name: CharacterName
    personality: CharacterText = ""
    visual_description: VisualDescription
    voice_name: CharacterVoice | None = Field(
        default=None,
        description="Omitted: a voice of the series' provider that nobody in the series uses.",
    )
    voice_style: VoiceStyle = ""
    style_prompt: StylePrompt | None = Field(
        default=None,
        description="M29: a library character's own style (422 in a series, which has one).",
    )


class CharacterUpdate(BaseModel):
    """Only the fields sent are changed. See §5 for what each change invalidates."""

    name: CharacterName | None = None
    personality: CharacterText | None = None
    visual_description: VisualDescription | None = None
    voice_name: CharacterVoice | None = None
    voice_style: VoiceStyle | None = None
    style_prompt: StylePrompt | None = Field(
        default=None,
        description="M29: library characters only; applies to versions made afterwards.",
    )
    speech_pace: SpeechPace | None = Field(
        default=None, description="M37: its lines' speech goes to draft, like a voice style."
    )
    likeness: CharacterLikeness | None = Field(
        default=None,
        description="M37: how a main design from photos looks; applies to the next design.",
    )


class CharacterJobsRead(BaseModel):
    """M29: a character and the jobs queued with it (a design, a photo description)."""

    character: CharacterRead
    jobs: list[JobRead]


class FromLibraryRequest(BaseModel):
    library_character_id: uuid.UUID
    look: LibraryLook = Field(
        default=LibraryLook.series_style,
        description="series_style: a new main design in the series' style, drawn from the "
        "library views (paid); library: the library's approved views copied as they are.",
    )
    name: CharacterName | None = Field(
        default=None, description="Omitted: the library character's name (must be free)."
    )


class LibraryUpdateRequest(BaseModel):
    look: LibraryLook = LibraryLook.series_style


class SaveToLibraryRequest(BaseModel):
    name: CharacterName | None = Field(
        default=None, description="Omitted: the character's name (must be free in the library)."
    )


class PhotoAsMainRequest(BaseModel):
    photo_id: uuid.UUID


class CharacterDraftRequest(BaseModel):
    phrase: str = Field(
        min_length=1,
        max_length=100,
        description="A name or a short phrase in the series language, e.g. 'qara quzu'.",
    )


class VoiceSuggestRequest(BaseModel):
    include_designed_voice: bool = Field(
        default=False,
        description="Also design a voice (Voice Design, paid) speaking the same line; it "
        "appears as a normal candidate.",
    )


class VoiceSuggestionRead(BaseModel):
    """A suggested prebuilt voice with the in-character line it spoke."""

    id: uuid.UUID
    character_id: uuid.UUID
    voice_name: str
    rank: int = Field(description="1 is the best match.")
    reason: str = Field(description="Why it fits, in the series language.")
    sample_text: str
    sample_url: str = Field(description="The spoken sample, relative to the API base URL.")
    created_at: datetime


class VoiceSuggestionList(BaseModel):
    suggestions: list[VoiceSuggestionRead]


class CharacterChangeRead(BaseModel):
    character: CharacterRead
    invalidations: list[InvalidationRead]


class VoicePreviewRequest(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=500)] | None = Field(
        default=None, description="Omitted: a short greeting in the series language."
    )
