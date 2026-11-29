import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.db.enums import (
    AmbientMode,
    CharacterView,
    MouthMotion,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)
from app.db.models.series import Series, SeriesStyleImage
from app.media.pronunciation import MAX_PRONUNCIATIONS
from app.schemas.character import CharacterRead
from app.schemas.location import LocationRead
from app.schemas.project import (
    AspectRatio,
    ImageCandidates,
    Language,
    NarrationStyle,
    PronunciationEntry,
    Pronunciations,
    StylePrompt,
    TargetDuration,
    Title,
    VoiceName,
)
from app.schemas.scene import InvalidationRead
from app.services.media_service import media_url
from app.services.voice_service import TtsProviders

SeriesText = Annotated[str, Field(max_length=4000)]
ShortText = Annotated[str, Field(max_length=500)]


class StyleImageRead(BaseModel):
    id: uuid.UUID
    position: int
    mime_type: str
    file_url: str = Field(description="Relative to the API base URL.")
    created_at: datetime

    @classmethod
    def from_model(cls, image: SeriesStyleImage) -> "StyleImageRead":
        return cls(
            id=image.id,
            position=image.position,
            mime_type=image.mime_type,
            file_url=f"/series/{image.series_id}/style-images/{image.id}/file",
            created_at=image.created_at,
        )


SpendingLimit = Annotated[float, Field(ge=0, le=100_000)]


class SeriesCreate(BaseModel):
    title: Title
    world_description: SeriesText = ""
    tone: ShortText = ""
    target_audience: ShortText = ""
    language: Language
    aspect_ratio: AspectRatio
    style_prompt: StylePrompt = ""
    tts_provider: TtsProviderName | None = Field(
        default=None, description="Omitted: the server default (TTS_PROVIDER)."
    )
    voice_name: VoiceName = Field(description="The narrator's voice.")
    narration_style: NarrationStyle = ""
    speech_pace: SpeechPace = Field(
        default=SpeechPace.normal,
        description="M37: how fast the narrator speaks (Gemini: a sentence in the style; "
        "ElevenLabs: the speech time-stretched).",
    )
    target_episode_duration_seconds: TargetDuration
    is_subtitles_enabled: bool = False
    video_resolution: VideoResolution | None = Field(
        default=None, description="Omitted: DEFAULT_VIDEO_RESOLUTION (720p); also the render size."
    )
    mouth_motion: MouthMotion = Field(
        default=MouthMotion.closed,
        description="Whether speakers move their mouths in AI clips (not lip-synced).",
    )
    ambient_mode: AmbientMode = Field(
        default=AmbientMode.keep,
        description="Default of every scene: keep or drop the clip's own sound under speech.",
    )
    quality_mode: QualityMode = Field(
        default=QualityMode.off,
        description="M33: automatic paid quality steps (an image fixed once after a major "
        "issue, two image candidates, a flagged voice redone once).",
    )
    image_candidates: ImageCandidates = Field(
        default=1, description="M33: images drawn per generation while quality mode is on."
    )
    spending_limit_usd: SpendingLimit | None = Field(
        default=None, description="Paid work past it is refused (409); null: no limit."
    )


class SeriesUpdate(BaseModel):
    """Only the fields sent are changed. `language` and `aspect_ratio` are locked once a
    character design or an episode scene exists (409). A new narrator voice, narration
    style, or TTS provider makes the affected audio of episodes in progress draft; a new
    provider also replaces the character voices it lacks (reported in `invalidations`)."""

    title: Title | None = None
    world_description: SeriesText | None = None
    tone: ShortText | None = None
    target_audience: ShortText | None = None
    language: Language | None = None
    aspect_ratio: AspectRatio | None = None
    style_prompt: StylePrompt | None = None
    tts_provider: TtsProviderName | None = None
    voice_name: VoiceName | None = None
    narration_style: NarrationStyle | None = None
    speech_pace: SpeechPace | None = Field(
        default=None, description="M37: its speech goes to draft, like a style change."
    )
    target_episode_duration_seconds: TargetDuration | None = None
    is_subtitles_enabled: bool | None = None
    video_resolution: VideoResolution | None = None
    mouth_motion: MouthMotion | None = None
    ambient_mode: AmbientMode | None = None
    quality_mode: QualityMode | None = Field(
        default=None, description="M33: applies to generations started afterwards."
    )
    image_candidates: ImageCandidates | None = None
    auto_start_clips: bool | None = Field(
        default=None,
        description="M36: start a scene's clip as soon as its image and speech are approved "
        "(the series spending limit applies).",
    )
    pronunciations: Pronunciations | None = Field(
        default=None,
        max_length=MAX_PRONUNCIATIONS,
        description="M36: the whole pronunciation list. A changed entry sends the audio of "
        "the lines that say the word (episodes in progress) back to draft.",
    )
    music_intro_track_id: uuid.UUID | None = Field(
        default=None, description="An approved intro track of the series; null clears it."
    )
    music_bed_track_id: uuid.UUID | None = Field(
        default=None, description="An approved bed track of the series; null clears it."
    )
    music_outro_track_id: uuid.UUID | None = Field(
        default=None, description="An approved outro track of the series; null clears it."
    )
    has_music_intro_outro: bool | None = Field(
        default=None, description="Whether episodes open and close with a music title card."
    )
    spending_limit_usd: SpendingLimit | None = Field(
        default=None, description="An explicit null removes the limit."
    )


class SeriesSummary(BaseModel):
    id: uuid.UUID
    title: str
    language: str
    aspect_ratio: str
    character_count: int
    cast_preview_urls: list[str] = Field(
        description="The main design images of the first characters (archived ones left "
        "out), for the series card; at most CAST_PREVIEW_LIMIT."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, series: Series) -> "SeriesSummary":
        return cls(
            id=series.id,
            title=series.title,
            language=series.language,
            aspect_ratio=series.aspect_ratio,
            character_count=len(series.characters),
            cast_preview_urls=cast_preview_urls(series),
            created_at=series.created_at,
            updated_at=series.updated_at,
        )


CAST_PREVIEW_LIMIT = 4


def cast_preview_urls(series: Series) -> list[str]:
    """The current main design file of each character in series order, skipping archived
    characters and characters without a design file yet."""
    urls: list[str] = []
    for character in series.characters:
        if character.archived_at is not None:
            continue
        design = character.current_design(CharacterView.main)
        url = media_url("character-designs", design) if design is not None else None
        if url is not None:
            urls.append(url)
        if len(urls) == CAST_PREVIEW_LIMIT:
            break
    return urls


class SeriesList(BaseModel):
    series: list[SeriesSummary]


class SeriesRead(BaseModel):
    id: uuid.UUID
    title: str
    world_description: str
    tone: str
    target_audience: str
    language: str
    aspect_ratio: str
    style_prompt: str
    tts_provider: TtsProviderName
    voice_name: str = Field(description="The narrator's voice.")
    narration_style: str
    speech_pace: SpeechPace = SpeechPace.normal
    target_episode_duration_seconds: int
    is_subtitles_enabled: bool
    video_resolution: VideoResolution
    mouth_motion: MouthMotion
    ambient_mode: AmbientMode
    quality_mode: QualityMode
    image_candidates: int
    auto_start_clips: bool
    pronunciations: list[PronunciationEntry]
    music_intro_track_id: uuid.UUID | None
    music_bed_track_id: uuid.UUID | None
    music_outro_track_id: uuid.UUID | None
    has_music_intro_outro: bool
    spending_limit_usd: float | None
    style_images: list[StyleImageRead]
    locations: list[LocationRead] = Field(description="Places its episodes come back to.")
    characters: list[CharacterRead]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, series: Series, *, tts_providers: TtsProviders) -> "SeriesRead":
        return cls(
            id=series.id,
            title=series.title,
            world_description=series.world_description,
            tone=series.tone,
            target_audience=series.target_audience,
            language=series.language,
            aspect_ratio=series.aspect_ratio,
            style_prompt=series.style_prompt,
            tts_provider=series.tts_provider,
            voice_name=series.voice_name,
            narration_style=series.narration_style,
            speech_pace=series.speech_pace,
            target_episode_duration_seconds=series.target_episode_duration_seconds,
            is_subtitles_enabled=series.is_subtitles_enabled,
            video_resolution=series.video_resolution,
            mouth_motion=series.mouth_motion,
            ambient_mode=series.ambient_mode,
            quality_mode=series.quality_mode,
            image_candidates=series.image_candidates,
            auto_start_clips=series.auto_start_clips,
            pronunciations=[
                PronunciationEntry.model_validate(item) for item in series.pronunciations or []
            ],
            music_intro_track_id=series.music_intro_track_id,
            music_bed_track_id=series.music_bed_track_id,
            music_outro_track_id=series.music_outro_track_id,
            has_music_intro_outro=series.has_music_intro_outro,
            spending_limit_usd=(
                float(series.spending_limit_usd) if series.spending_limit_usd is not None else None
            ),
            style_images=[StyleImageRead.from_model(image) for image in series.style_images],
            locations=[LocationRead.from_model(location) for location in series.locations],
            characters=[
                CharacterRead.from_model(character, series=series, tts_providers=tts_providers)
                for character in series.characters
            ],
            created_at=series.created_at,
            updated_at=series.updated_at,
        )


class SeriesChangeRead(SeriesRead):
    """The series after a change, plus what changed in episodes in progress and why
    (including every character voice the new TTS provider replaced)."""

    invalidations: list[InvalidationRead]
