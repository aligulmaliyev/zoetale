import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from app.db.enums import (
    AmbientMode,
    CastLook,
    MouthMotion,
    MusicMode,
    MusicRole,
    ProjectFormat,
    ProjectStage,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)
from app.db.models.project import Project
from app.media.pronunciation import MAX_PRONUNCIATIONS
from app.providers.base import (
    MAX_CAST_PER_EPISODE,
    MAX_NARRATION_CAST,
    MAX_RECURRING_SUBJECTS,
    MAX_SUBJECT_DESCRIPTION_LENGTH,
    MAX_SUBJECT_NAME_LENGTH,
)
from app.schemas.asset import RenderAssetRead
from app.schemas.character import CharacterRead, LibraryCastMemberRead
from app.schemas.scene import InvalidationRead, SceneRead
from app.services.media_service import media_url
from app.services.music_service import effective_tracks
from app.services.project_settings import effective_settings
from app.services.review_service import review_count
from app.services.script_source import MAX_SOURCE_CHARS
from app.services.voice_service import TtsProviders

AspectRatio = Literal["16:9", "9:16"]
MAX_TARGET_DURATION_SECONDS = 600

Title = Annotated[str, Field(min_length=1, max_length=200)]
Topic = Annotated[str, Field(min_length=1, max_length=2000)]
Language = Annotated[
    str,
    Field(
        max_length=35,
        pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$",
        description="BCP 47, e.g. en-US or az-AZ.",
    ),
]
VoiceName = Annotated[
    str,
    Field(min_length=1, max_length=200, description="A voice ID of the project's TTS provider."),
]
TargetDuration = Annotated[int, Field(gt=0, le=MAX_TARGET_DURATION_SECONDS)]
StylePrompt = Annotated[str, Field(max_length=2000)]
# M33: images drawn per generation while quality mode is on.
ImageCandidates = Literal[1, 2]
NarrationStyle = Annotated[
    str,
    Field(
        max_length=500,
        description="Delivery instruction for the voice, e.g. 'calm documentary narrator'. "
        "Sent to Gemini TTS as the speech style.",
    ),
]


class ProjectCreate(BaseModel):
    """A narration project; episodes are created inside a series. A `format` field is
    422: cartoons are episodes of a series (`POST /series/{series_id}/episodes`)."""

    @model_validator(mode="before")
    @classmethod
    def _reject_format(cls, data: Any) -> Any:
        if isinstance(data, dict) and "format" in data:
            raise ValueError(
                "POST /projects creates narration projects only and takes no 'format'. "
                "Cartoons are episodes of a series: create a series, then "
                "POST /series/{series_id}/episodes."
            )
        return data

    title: Title
    topic: Topic
    language: Language
    voice_name: VoiceName
    tts_provider: TtsProviderName | None = Field(
        default=None, description="Omitted: the server default (TTS_PROVIDER)."
    )
    narration_style: NarrationStyle = ""
    speech_pace: SpeechPace = Field(
        default=SpeechPace.normal,
        description="M37: how fast the narrator speaks (Gemini: a sentence in the style; "
        "ElevenLabs: the speech time-stretched).",
    )
    aspect_ratio: AspectRatio
    target_duration_seconds: TargetDuration
    style_prompt: StylePrompt = ""
    video_resolution: VideoResolution | None = Field(
        default=None, description="Omitted: DEFAULT_VIDEO_RESOLUTION (720p); also the render size."
    )
    mouth_motion: MouthMotion = Field(
        default=MouthMotion.closed,
        description="Whether speakers move their mouths in AI clips (not lip-synced).",
    )
    ambient_mode: AmbientMode = Field(
        default=AmbientMode.drop,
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
    allow_kit_text: bool = Field(
        default=False,
        description="Release 1.9: its images may show numbers and names printed on clothing "
        "(a football kit).",
    )
    character_ids: list[uuid.UUID] = Field(
        default_factory=list,
        max_length=MAX_NARRATION_CAST,
        description="M34: characters of your library its scene images may show, in order "
        "(each with an approved main design, not archived).",
    )


class RecurringSubjectRead(BaseModel):
    """M33: a person, animal, place, or object that recurs in a narration project's
    scenes, drawn from one fixed English description."""

    id: uuid.UUID
    name: str
    description: str


class RecurringSubjectUpdate(BaseModel):
    id: uuid.UUID | None = Field(
        default=None, description="An existing subject's id; omitted for a new subject."
    )
    name: str = Field(min_length=1, max_length=MAX_SUBJECT_NAME_LENGTH)
    description: str = Field(
        min_length=1,
        max_length=MAX_SUBJECT_DESCRIPTION_LENGTH,
        description="English: how it looks, added word for word to the image prompts.",
    )


class PronunciationEntry(BaseModel):
    """M36: how to say a word: `word` is respelled as `say` in the text sent to TTS."""

    word: str = Field(min_length=1, max_length=60)
    say: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def _strip(self) -> "PronunciationEntry":
        self.word, self.say = self.word.strip(), self.say.strip()
        if not self.word or not self.say:
            raise ValueError("A pronunciation needs a word and how to say it.")
        return self


def _each_word_once(entries: list[PronunciationEntry]) -> list[PronunciationEntry]:
    words = [entry.word.lower() for entry in entries]
    if len(set(words)) != len(words):
        raise ValueError("Each word may be in the pronunciation list once.")
    return entries


# M36: at most MAX_PRONUNCIATIONS (the field's max_length), each word once ignoring case.
type Pronunciations = Annotated[list[PronunciationEntry], AfterValidator(_each_word_once)]


class ProjectUpdate(BaseModel):
    """Only the fields sent are changed.

    Narration: `language`, `aspect_ratio` and `target_duration_seconds` are locked once the
    project has scenes (409). `tts_provider` and `voice_name` are validated together (422
    if the voice does not belong to the provider, or the provider is not available).
    Changing the voice, the provider, or `narration_style` makes the audio spoken with it
    draft (409 while it is generating).

    Episode: only `title`, `topic`, `target_duration_seconds` (locked once it has scenes)
    and `is_subtitles_enabled`; null for the last two means the series default. Inherited
    standards are 422: change them on the series.
    """

    title: Title | None = None
    topic: Topic | None = None
    language: Language | None = None
    voice_name: VoiceName | None = None
    tts_provider: TtsProviderName | None = None
    narration_style: NarrationStyle | None = None
    speech_pace: SpeechPace | None = Field(
        default=None, description="M37: its speech goes to draft, like a style change."
    )
    aspect_ratio: AspectRatio | None = None
    target_duration_seconds: TargetDuration | None = None
    style_prompt: StylePrompt | None = None
    is_subtitles_enabled: bool | None = None
    video_resolution: VideoResolution | None = Field(
        default=None, description="Narration only; applies to clips started afterwards."
    )
    mouth_motion: MouthMotion | None = Field(
        default=None, description="Narration only; applies to clips started afterwards."
    )
    ambient_mode: AmbientMode | None = Field(
        default=None, description="Narration only; applies to renders started afterwards."
    )
    music_mode: MusicMode | None = Field(
        default=None, description="Episodes only: the series' music, none, or its own picks."
    )
    quality_mode: QualityMode | None = Field(
        default=None, description="M33, narration only: applies to generations started afterwards."
    )
    image_candidates: ImageCandidates | None = Field(
        default=None, description="M33, narration only: images drawn per generation."
    )
    allow_kit_text: bool | None = Field(
        default=None,
        description="Release 1.9, narration only: numbers and names printed on clothing may "
        "appear in its images; applies to images started afterwards.",
    )
    recurring_subjects: list[RecurringSubjectUpdate] | None = Field(
        default=None,
        max_length=MAX_RECURRING_SUBJECTS,
        description="M33, narration only: replaces the whole list (entries with an id keep "
        "it). A changed or deleted subject sends the images of the scenes showing it back "
        "to draft.",
    )
    pronunciations: Pronunciations | None = Field(
        default=None,
        max_length=MAX_PRONUNCIATIONS,
        description="M36, narration only: the whole pronunciation list. A changed entry "
        "sends the audio of the scenes that say the word back to draft.",
    )
    music_intro_track_id: uuid.UUID | None = Field(
        default=None, description="Episodes (custom music): an approved intro track; null clears."
    )
    music_bed_track_id: uuid.UUID | None = Field(
        default=None, description="Episodes (custom music): an approved bed track; null clears."
    )
    music_outro_track_id: uuid.UUID | None = Field(
        default=None, description="Episodes (custom music): an approved outro track; null clears."
    )


class ProjectSummary(BaseModel):
    id: uuid.UUID
    title: str
    topic: str
    format: ProjectFormat
    series_id: uuid.UUID | None
    stage: ProjectStage
    aspect_ratio: str
    scene_count: int
    thumbnail_url: str | None = Field(
        description="The first scene image that has a file: the poster of the project card."
    )
    review_count: int = Field(
        description="Items waiting for the user's review: scene scripts and the current "
        "image, audio, clip, line audio, and render that are pending approval."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, project: Project) -> "ProjectSummary":
        return cls(
            id=project.id,
            title=project.title,
            topic=project.topic,
            format=project.format,
            series_id=project.series_id,
            stage=project.stage,
            aspect_ratio=effective_settings(project).aspect_ratio,
            scene_count=len(project.scenes),
            thumbnail_url=thumbnail_url(project),
            review_count=review_count(project),
            created_at=project.created_at,
            updated_at=project.updated_at,
        )


def thumbnail_url(project: Project) -> str | None:
    """The image of the first scene that has an image file (the poster of a project card)."""
    for scene in project.scenes:
        if scene.current_image is not None:
            url = media_url("images", scene.current_image)
            if url is not None:
                return url
    return None


class EpisodeOverrides(BaseModel):
    """An episode's own values; null means the series default."""

    target_duration_seconds: int | None
    is_subtitles_enabled: bool | None


class EpisodeMusicRead(BaseModel):
    """A project's music: its mode, its own picks (used with `custom`), and the tracks it
    plays now (approved ones only). Episodes pick from their series' library, narration
    projects from their own (`off` or `custom`)."""

    music_mode: MusicMode
    music_intro_track_id: uuid.UUID | None
    music_bed_track_id: uuid.UUID | None
    music_outro_track_id: uuid.UUID | None
    playing_intro_track_id: uuid.UUID | None
    playing_bed_track_id: uuid.UUID | None
    playing_outro_track_id: uuid.UUID | None

    @classmethod
    def from_model(cls, project: Project) -> "EpisodeMusicRead":
        playing = effective_tracks(project)

        def playing_id(role: MusicRole) -> uuid.UUID | None:
            track = playing[role]
            return track.id if track is not None else None

        return cls(
            music_mode=project.music_mode
            or (MusicMode.series if project.is_cartoon else MusicMode.off),
            music_intro_track_id=project.music_intro_track_id,
            music_bed_track_id=project.music_bed_track_id,
            music_outro_track_id=project.music_outro_track_id,
            playing_intro_track_id=playing_id(MusicRole.intro),
            playing_bed_track_id=playing_id(MusicRole.bed),
            playing_outro_track_id=playing_id(MusicRole.outro),
        )


class ProjectRead(BaseModel):
    """A narration project or an episode. An episode's settings are its series'
    standards (with its overrides); change them on the series."""

    id: uuid.UUID
    title: str
    topic: str
    format: ProjectFormat
    series_id: uuid.UUID | None
    language: str
    voice_name: str = Field(description="The narrator's voice.")
    tts_provider: TtsProviderName
    narration_style: str
    speech_pace: SpeechPace = SpeechPace.normal
    aspect_ratio: str
    target_duration_seconds: int
    style_prompt: str
    is_subtitles_enabled: bool = Field(description="The default of 'Burn in subtitles'.")
    video_resolution: VideoResolution
    mouth_motion: MouthMotion
    ambient_mode: AmbientMode = Field(
        description="The default of every scene (episode: its series'); a scene may override it."
    )
    episode_overrides: EpisodeOverrides | None = Field(description="Episodes only.")
    music: EpisodeMusicRead | None = Field(
        description="The music it plays (episodes: from the series; narration: its own)."
    )
    quality_mode: QualityMode = Field(description="M33 (episodes: their series').")
    image_candidates: int = Field(description="M33 (episodes: their series').")
    allow_kit_text: bool = Field(
        default=False,
        description="Release 1.9, narration: numbers and names on clothing are allowed in its "
        "images (episodes: false).",
    )
    auto_start_clips: bool = Field(
        description="M36: clips start as soon as a scene's image and speech are approved "
        "(episodes: their series')."
    )
    auto_clips_remaining_usd: float | None = Field(
        description="M36, narration: what is left of the total seen when it was switched on."
    )
    stage: ProjectStage
    recurring_subjects: list[RecurringSubjectRead] = Field(
        description="M33, narration only: the recurring subjects."
    )
    pronunciations: list[PronunciationEntry] = Field(
        description="M36: the pronunciation list (episodes: their series')."
    )
    cast: list[CharacterRead] = Field(description="Episodes only: the cast, in order.")
    library_cast: list[LibraryCastMemberRead] = Field(
        description="M34, narration only: the library characters its scene images may "
        "show, in order."
    )
    scenes: list[SceneRead]
    current_render: RenderAssetRead | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, project: Project, *, tts_providers: TtsProviders) -> "ProjectRead":
        settings = effective_settings(project)
        render = project.current_render
        series = project.series
        return cls(
            id=project.id,
            title=project.title,
            topic=project.topic,
            format=project.format,
            series_id=project.series_id,
            language=settings.language,
            voice_name=settings.voice_name,
            tts_provider=settings.tts_provider,
            narration_style=settings.narration_style,
            speech_pace=settings.speech_pace,
            aspect_ratio=settings.aspect_ratio,
            target_duration_seconds=settings.target_duration_seconds,
            style_prompt=settings.style_prompt,
            is_subtitles_enabled=settings.is_subtitles_enabled,
            video_resolution=settings.video_resolution,
            mouth_motion=settings.mouth_motion,
            ambient_mode=settings.ambient_mode,
            quality_mode=settings.quality_mode,
            image_candidates=settings.image_candidates,
            allow_kit_text=project.allow_kit_text,
            auto_start_clips=settings.auto_start_clips,
            auto_clips_remaining_usd=(
                float(project.auto_clips_remaining_usd)
                if project.auto_clips_remaining_usd is not None
                else None
            ),
            music=EpisodeMusicRead.from_model(project),
            episode_overrides=(
                EpisodeOverrides(
                    target_duration_seconds=project.target_duration_seconds,
                    is_subtitles_enabled=project.is_subtitles_enabled,
                )
                if project.is_cartoon
                else None
            ),
            stage=project.stage,
            recurring_subjects=[
                RecurringSubjectRead.model_validate(subject)
                for subject in project.recurring_subjects
            ],
            pronunciations=[
                PronunciationEntry(word=word, say=say) for word, say in settings.pronunciations
            ],
            cast=[
                CharacterRead.from_model(character, series=series, tts_providers=tts_providers)
                for character in project.cast
            ]
            if series is not None
            else [],
            library_cast=[
                LibraryCastMemberRead.from_model(link.character, look=link.look)
                for link in project.library_cast_links
            ],
            scenes=[SceneRead.from_model(scene) for scene in project.scenes],
            current_render=RenderAssetRead.from_model(render) if render is not None else None,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )


class ProjectList(BaseModel):
    projects: list[ProjectSummary]


class ProjectChangeRead(ProjectRead):
    """The project after a change, plus what became stale and why."""

    invalidations: list[InvalidationRead]


class ScriptGenerate(BaseModel):
    """Optional: what the script is written from besides the topic."""

    source_text: str | None = Field(
        default=None,
        max_length=MAX_SOURCE_CHARS,
        description="Your own script (with `keep_wording`) or material to base it on: an "
        "article, notes, a product description.",
    )
    source_url: str | None = Field(
        default=None,
        max_length=2000,
        description="A public web page (http/https) whose text the script is based on; read "
        "when the job runs.",
    )
    keep_wording: bool = Field(
        default=False,
        description="Narration projects: keep `source_text` word for word, split into "
        "scenes (one per paragraph when it has 3 to 20); only the image prompts are written.",
    )

    @model_validator(mode="after")
    def _one_source(self) -> "ScriptGenerate":
        if self.source_text and self.source_url:
            raise ValueError("Give either your text or a web address, not both.")
        if self.keep_wording and not (self.source_text and self.source_text.strip()):
            raise ValueError("Paste your script to keep its words.")
        if self.source_url and not self.source_url.strip().lower().startswith(
            ("http://", "https://")
        ):
            raise ValueError("Enter a web address that starts with http:// or https://.")
        return self


class EpisodeCreate(BaseModel):
    title: Title
    topic: Topic = Field(description="The episode's synopsis.")
    character_ids: list[uuid.UUID] = Field(
        default_factory=list,
        max_length=MAX_CAST_PER_EPISODE,
        description="The cast: ready characters of the series, in order; empty for an "
        "episode only the narrator speaks.",
    )
    target_duration_seconds: TargetDuration | None = Field(
        default=None, description="Omitted: the series' target episode duration."
    )
    is_subtitles_enabled: bool | None = Field(
        default=None, description="Omitted: the series default."
    )


class CastMemberCreate(BaseModel):
    character_id: uuid.UUID
    look: CastLook | None = Field(
        default=None,
        description="M34b, narration only: omitted, `project_style` when the project has a "
        "style prompt, else `library` (422 for an episode).",
    )


class CastMemberUpdate(BaseModel):
    """M34b: how a narration project draws a library character it casts."""

    look: CastLook


class CastMemberReplace(BaseModel):
    """M37: the library character that takes a narration cast member's place."""

    with_character_id: uuid.UUID


class StoryOutlineRead(BaseModel):
    """M33: the beat sheet the current script was written from (English, read-only)."""

    job_id: uuid.UUID
    hook: str
    beats: list[str]
    landing: str
    scenes: list[str]
