from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, Self

from pydantic import BaseModel, Field, SecretStr, ValidationInfo, model_validator
from starlette.requests import Request
from starlette.responses import Response

from app.db.enums import (
    MAX_AUDIO_TAGS,
    AmbienceProviderName,
    AudioTag,
    SceneShot,
    VideoProviderName,
    VideoResolution,
)
from app.media.subtitles import TimedWord

AspectRatio = Literal["16:9", "9:16"]


_NARRATION_DESCRIPTION = (
    "Spoken text for this scene: one or two short sentences, at most 7 seconds to say, "
    "numbers written as words."
)

# M33: recurring subjects of a narration script, each drawn from one fixed description.
MAX_RECURRING_SUBJECTS = 4
MAX_SUBJECT_NAME_LENGTH = 40
MAX_SUBJECT_DESCRIPTION_LENGTH = 400


class RecurringSubject(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=MAX_SUBJECT_NAME_LENGTH,
        description="A short name in the narration language, e.g. 'Bulaq' or 'the old fox'.",
    )
    description: str = Field(
        min_length=1,
        max_length=MAX_SUBJECT_DESCRIPTION_LENGTH,
        description="English, one fixed visual description (15-40 words): kind, size, shape, "
        "colours, clothes or markings, distinctive features; no action, no setting.",
    )


_SUBJECTS_DESCRIPTION = (
    "The people, animals, places, or objects that appear in more than one scene, at most "
    f"{MAX_RECURRING_SUBJECTS}; empty when nothing recurs."
)
_SUBJECT_NAMES_DESCRIPTION = (
    "The names of the recurring subjects this scene's image shows, exactly as listed."
)
# M34: a narration project's library characters shown in a scene's image.
_CHARACTER_NAMES_DESCRIPTION = (
    "The cast members this scene's image shows, exactly as listed, most important first; "
    "empty when no cast is given or none is shown."
)
# Release 1.9: otherwise the image keeps everyone but the main subjects out of the picture.
_BACKGROUND_CROWD_DESCRIPTION = (
    "True only for a crowded place where people far in the background belong in the "
    "picture (a stadium, a concert, a busy market or street); false otherwise."
)


def check_scene_characters(
    scene_character_names: Sequence[Sequence[str]], info: ValidationInfo
) -> None:
    """M34: with the cast names in the validation context (`CAST_NAMES_CONTEXT`), raise
    ValueError for a scene showing someone outside the narration cast, or too many: the
    writer never invents characters."""
    cast_names = (info.context or {}).get(CAST_NAMES_CONTEXT)
    if cast_names is None:
        return
    known = {name.strip().casefold() for name in cast_names}
    for index, names in enumerate(scene_character_names, start=1):
        unknown = sorted(name for name in names if name.strip().casefold() not in known)
        if unknown:
            raise ValueError(f"Scene {index} shows characters outside the cast: {unknown}.")
        if len(names) > MAX_NARRATION_CAST:
            raise ValueError(f"Scene {index} shows more than {MAX_NARRATION_CAST} characters.")


def check_recurring_subjects(
    subjects: Sequence[RecurringSubject], scene_subject_names: Sequence[Sequence[str]]
) -> None:
    """Raise ValueError for duplicate subject names (ignoring case) or a scene that names a
    subject the script does not list."""
    names = [subject.name.strip().casefold() for subject in subjects]
    if len(set(names)) != len(names):
        raise ValueError("Give every recurring subject its own name.")
    for index, scene_names in enumerate(scene_subject_names, start=1):
        unknown = sorted(name for name in scene_names if name.strip().casefold() not in names)
        if unknown:
            raise ValueError(f"Scene {index} names subjects that are not listed: {unknown}.")


# M33: an image prompt written as parts and joined in a fixed order into one text.
class ImagePromptParts(BaseModel):
    shot: str = Field(
        description="English: the shot, lens, and camera angle, e.g. 'Wide shot, 24 mm lens, "
        "low angle'."
    )
    subject: str = Field(
        description="English: the main subject caught in the middle of its one action, and "
        "where it is in the frame (left, centre, or right; front or back)."
    )
    setting: str = Field(description="English: the place, in the same words when it returns.")
    light: str = Field(description="English: the time of day and the light source.")
    mood: str = Field(description="English: the mood, in a few words.")

    def joined(self) -> str:
        return join_image_prompt(self)


def join_image_prompt(parts: ImagePromptParts) -> str:
    """'Shot. Subject. Setting: … Light: … Mood: …', leaving out empty parts."""

    def sentence(text: str) -> str:
        text = " ".join(text.split()).rstrip(". ")
        return f"{text}." if text else ""

    pieces = [
        sentence(parts.shot),
        sentence(parts.subject),
        f"Setting: {sentence(parts.setting)}" if parts.setting.strip() else "",
        f"Light: {sentence(parts.light)}" if parts.light.strip() else "",
        f"Mood: {sentence(parts.mood)}" if parts.mood.strip() else "",
    ]
    return " ".join(piece for piece in pieces if piece)


def _plain_prompt_as_parts(data: object) -> object:
    """A plain `image_prompt` string (older answers, the placeholders) becomes the subject
    part of `image`."""
    if isinstance(data, dict) and "image" not in data and "image_prompt" in data:
        data = dict(data)
        text = str(data.pop("image_prompt"))
        data["image"] = {"shot": "", "subject": text, "setting": "", "light": "", "mood": ""}
    return data


class GeneratedScene(BaseModel):
    narration: str = Field(description=_NARRATION_DESCRIPTION)
    image_prompt: str = Field(
        description="English, 40-80 words: shot and lens, subject caught mid-action and placed "
        "in the frame, setting, light, mood; no art style, no text in the image."
    )
    subject_names: list[str] = Field(default_factory=list, description=_SUBJECT_NAMES_DESCRIPTION)
    character_names: list[str] = Field(
        default_factory=list, description=_CHARACTER_NAMES_DESCRIPTION
    )
    has_background_crowd: bool = Field(default=False, description=_BACKGROUND_CROWD_DESCRIPTION)


class GeneratedScript(BaseModel):
    title: str
    recurring_subjects: list[RecurringSubject] = Field(
        default_factory=list, max_length=MAX_RECURRING_SUBJECTS, description=_SUBJECTS_DESCRIPTION
    )
    scenes: list[GeneratedScene] = Field(min_length=3, max_length=20)

    @model_validator(mode="after")
    def _check_subjects(self, info: ValidationInfo) -> Self:
        check_recurring_subjects(
            self.recurring_subjects, [scene.subject_names for scene in self.scenes]
        )
        check_scene_characters([scene.character_names for scene in self.scenes], info)
        return self


class WrittenScene(BaseModel):
    """M33: a scene as the narration writer answers it: the image prompt as parts."""

    narration: str = Field(description=_NARRATION_DESCRIPTION)
    image: ImagePromptParts
    subject_names: list[str] = Field(default_factory=list, description=_SUBJECT_NAMES_DESCRIPTION)
    character_names: list[str] = Field(
        default_factory=list, description=_CHARACTER_NAMES_DESCRIPTION
    )
    has_background_crowd: bool = Field(default=False, description=_BACKGROUND_CROWD_DESCRIPTION)

    @model_validator(mode="before")
    @classmethod
    def _accept_plain_prompt(cls, data: object) -> object:
        return _plain_prompt_as_parts(data)


class WrittenScript(BaseModel):
    """M33: the narration writer's answer; `to_script` joins each image prompt."""

    title: str
    recurring_subjects: list[RecurringSubject] = Field(
        default_factory=list, max_length=MAX_RECURRING_SUBJECTS, description=_SUBJECTS_DESCRIPTION
    )
    scenes: list[WrittenScene] = Field(min_length=3, max_length=20)

    @model_validator(mode="after")
    def _check_subjects(self, info: ValidationInfo) -> Self:
        check_recurring_subjects(
            self.recurring_subjects, [scene.subject_names for scene in self.scenes]
        )
        check_scene_characters([scene.character_names for scene in self.scenes], info)
        return self

    def to_script(self) -> GeneratedScript:
        return GeneratedScript(
            title=self.title,
            recurring_subjects=self.recurring_subjects,
            scenes=[
                GeneratedScene(
                    narration=scene.narration,
                    image_prompt=scene.image.joined(),
                    subject_names=scene.subject_names,
                    character_names=scene.character_names,
                    has_background_crowd=scene.has_background_crowd,
                )
                for scene in self.scenes
            ],
        )


# Episode scripts (§8). The speaker of a narrator line; never a character name.
NARRATOR_SPEAKER = "narrator"
MAX_CAST_PER_EPISODE = 6
# M34: library characters per narration project; also the character image budget.
MAX_NARRATION_CAST = 4
MAX_CHARACTERS_PER_SERIES = 12
MAX_LINES_PER_SCENE = 8
VoiceGender = Literal["female", "male", "neutral"]
# Validation context key: the cast names an episode script may use.
CAST_NAMES_CONTEXT = "cast_names"


@dataclass(frozen=True)
class CastMember:
    """A character the script writer may use (it never invents others)."""

    name: str
    personality: str
    visual_description: str


class GeneratedLine(BaseModel):
    speaker: str = Field(
        description=f"A cast member's name exactly as listed, or '{NARRATOR_SPEAKER}'."
    )
    text: str = Field(
        min_length=1,
        description="Spoken text: one or two short sentences, at most about 15 words, numbers "
        "written as words.",
    )
    style: str = Field(
        default="",
        description="Emotion / delivery in English, one to four words, e.g. 'warm, slow', "
        "'whispering'; empty for neutral.",
    )
    audio_tags: list[AudioTag] = Field(
        default_factory=list,
        max_length=MAX_AUDIO_TAGS,
        description="At most two delivery tags from the list, only where the line clearly "
        "needs one (a whisper, a laugh, a sigh); empty for most lines.",
    )


# The speech pace the writer plans with when nothing has been measured yet (M32:
# `services/speech_rate.py` measures it from the owner's approved audio).
DEFAULT_WORDS_PER_SECOND = 2.5
# M32: dialogue seen on screen shows at most this many of its speakers (lip-sync).
MAX_ON_SCREEN_SPEAKERS = 2


class GeneratedEpisodeScene(BaseModel):
    shot: SceneShot = Field(
        description="The framing: 'close_up' (one or two faces fill the frame), "
        "'medium_two_shot' (characters from the waist up), or 'wide' (the whole place)."
    )
    image_prompt: str = Field(
        description="English, 30-70 words: shot, the visible characters by name placed in the "
        "frame and caught mid-action, setting, light, mood; no looks, no art style, no text."
    )
    character_names: list[str] = Field(
        description="Names of the cast members visible in the image, the speakers first."
    )
    lines: list[GeneratedLine] = Field(min_length=1, max_length=MAX_LINES_PER_SCENE)
    has_dialogue_on_screen: bool = Field(
        description="True when a character visible in the image speaks a line here (their "
        "lips move with the voice): never in a wide shot, at most two such speakers."
    )
    has_background_crowd: bool = Field(default=False, description=_BACKGROUND_CROWD_DESCRIPTION)

    def shown_speakers(self) -> set[str]:
        """The speakers (cast members) who are also shown in the image, case-folded."""
        shown = {name.strip().casefold() for name in self.character_names}
        return {
            line.speaker.strip().casefold()
            for line in self.lines
            if line.speaker.strip().casefold() in shown - {NARRATOR_SPEAKER}
        }


class WrittenEpisodeScene(BaseModel):
    """M33: an episode scene as the writer answers it: the image prompt as parts."""

    shot: SceneShot = Field(
        description="The framing: 'close_up' (one or two faces fill the frame), "
        "'medium_two_shot' (characters from the waist up), or 'wide' (the whole place)."
    )
    image: ImagePromptParts = Field(
        description="The picture: the visible cast members by name, placed in the frame and "
        "caught mid-action; no looks, no art style, no text."
    )
    character_names: list[str] = Field(
        description="Names of the cast members visible in the image, the speakers first."
    )
    lines: list[GeneratedLine] = Field(min_length=1, max_length=MAX_LINES_PER_SCENE)
    has_dialogue_on_screen: bool = Field(
        description="True when a character visible in the image speaks a line here (their "
        "lips move with the voice): never in a wide shot, at most two such speakers."
    )
    has_background_crowd: bool = Field(default=False, description=_BACKGROUND_CROWD_DESCRIPTION)

    @model_validator(mode="before")
    @classmethod
    def _accept_plain_prompt(cls, data: object) -> object:
        return _plain_prompt_as_parts(data)


class WrittenEpisodeScript(BaseModel):
    title: str
    scenes: list[WrittenEpisodeScene] = Field(min_length=3, max_length=20)

    def to_script(self, cast_names: Sequence[str]) -> "GeneratedEpisodeScript":
        """The script with joined image prompts, validated against the cast and the shot
        plan (raises ValidationError)."""
        scenes = []
        for scene in self.scenes:
            data = scene.model_dump(exclude={"image"})
            data["image_prompt"] = scene.image.joined()
            scenes.append(data)
        return GeneratedEpisodeScript.model_validate(
            {"title": self.title, "scenes": scenes},
            context={CAST_NAMES_CONTEXT: list(cast_names)},
        )


def validate_written_episode_script(
    raw_json: str, cast_names: Sequence[str]
) -> WrittenEpisodeScript:
    """Parse the writer's answer and check it converts (cast, shot plan)."""
    written = WrittenEpisodeScript.model_validate_json(raw_json)
    written.to_script(cast_names)
    return written


class GeneratedEpisodeScript(BaseModel):
    """Scenes of dialogue for a given cast. Validate with the cast names in the context
    (`validate_episode_script`): every speaker and shown character must be one of them."""

    title: str
    scenes: list[GeneratedEpisodeScene] = Field(min_length=3, max_length=20)

    @model_validator(mode="after")
    def _check_cast(self, info: ValidationInfo) -> Self:
        cast_names = (info.context or {}).get(CAST_NAMES_CONTEXT)
        if cast_names is not None:
            check_episode_cast(self, cast_names)
        check_shot_plan(self)
        return self


def check_shot_plan(script: GeneratedEpisodeScript) -> None:
    """M32: raise ValueError for a shot plan lip-sync cannot follow: dialogue on screen in a
    wide shot, or with more than two of its speakers shown. A scene marked as dialogue on
    screen whose speakers are all off screen is corrected (nothing to ask again)."""
    for index, scene in enumerate(script.scenes, start=1):
        if not scene.has_dialogue_on_screen:
            continue
        speakers = scene.shown_speakers()
        if not speakers:
            scene.has_dialogue_on_screen = False
            continue
        if scene.shot is SceneShot.wide:
            raise ValueError(f"Scene {index} is a wide shot: it cannot have dialogue on screen.")
        if len(speakers) > MAX_ON_SCREEN_SPEAKERS:
            raise ValueError(
                f"Scene {index} shows {len(speakers)} speakers; dialogue on screen shows at "
                f"most {MAX_ON_SCREEN_SPEAKERS}."
            )


def check_episode_cast(script: GeneratedEpisodeScript, cast_names: Sequence[str]) -> None:
    """Raise ValueError if a scene names someone outside the cast (ignoring case): the
    writer must never invent characters."""
    known = {name.strip().casefold() for name in cast_names}
    for index, scene in enumerate(script.scenes, start=1):
        unknown = {
            name for name in scene.character_names if name.strip().casefold() not in known
        } | {
            line.speaker
            for line in scene.lines
            if line.speaker.strip().casefold() not in known | {NARRATOR_SPEAKER}
        }
        if unknown:
            raise ValueError(f"Scene {index} names characters outside the cast: {sorted(unknown)}.")


def validate_episode_script(raw_json: str, cast_names: Sequence[str]) -> GeneratedEpisodeScript:
    """Parse and validate a provider's JSON answer against the schema and the cast."""
    return GeneratedEpisodeScript.model_validate_json(
        raw_json, context={CAST_NAMES_CONTEXT: list(cast_names)}
    )


# Character drafts and voice suggestions (§8 "Series characters", M16).
# Validation context keys: names a draft must not take, voices a suggestion may name.
EXISTING_NAMES_CONTEXT = "existing_names"
VOICE_NAMES_CONTEXT = "voice_names"
SUGGESTION_COUNT_CONTEXT = "suggestion_count"
SAMPLE_MAX_CHARS_CONTEXT = "sample_max_chars"
MAX_CHARACTER_NAME_LENGTH = 60
MAX_PERSONALITY_LENGTH = 2000
MAX_VISUAL_DESCRIPTION_LENGTH = 2000
MAX_VOICE_STYLE_LENGTH = 500


class CharacterDraft(BaseModel):
    """A character drafted from a name or a short phrase; the user edits and saves it.
    Validate with the series' existing names in the context (`validate_character_draft`)."""

    name: str = Field(
        min_length=1,
        max_length=MAX_CHARACTER_NAME_LENGTH,
        description="The character's name in the series language.",
    )
    personality: str = Field(
        max_length=MAX_PERSONALITY_LENGTH,
        description="Two or three sentences in the series language: temperament, habits, "
        "how they talk.",
    )
    visual_description: str = Field(
        min_length=1,
        max_length=MAX_VISUAL_DESCRIPTION_LENGTH,
        description="In English: body, colours, clothes, distinctive features; no background.",
    )
    voice_style: str = Field(
        max_length=MAX_VOICE_STYLE_LENGTH,
        description="In English, a few words on how the voice sounds, e.g. 'soft, shy, "
        "slightly high'.",
    )

    @model_validator(mode="after")
    def _check_name(self, info: ValidationInfo) -> Self:
        name = self.name.strip().casefold()
        if name == NARRATOR_SPEAKER:
            raise ValueError(f"'{NARRATOR_SPEAKER}' is reserved.")
        existing = (info.context or {}).get(EXISTING_NAMES_CONTEXT) or []
        if name in {item.strip().casefold() for item in existing}:
            raise ValueError(f"The series already has a character named '{self.name}'.")
        return self


@dataclass(frozen=True)
class EpisodeRecap:
    """An earlier episode of the series, for story continuity: its number, title, and the
    synopsis it was written from."""

    number: int
    title: str
    synopsis: str


# --- Scene rewrites ------------------------------------------------------------------------

REWRITE_LINE_COUNT_CONTEXT = "line_count"
MAX_REWRITE_INSTRUCTION_LENGTH = 500


@dataclass(frozen=True)
class RewriteLine:
    """One dialogue line as the rewriter sees it: who speaks (a cast name or `narrator`)."""

    speaker: str
    text: str


@dataclass(frozen=True)
class SceneToRewrite:
    """A scene's script for a rewrite: its narration (narration projects) or dialogue lines
    (episodes), its image prompt, and the neighbouring scenes' text for context."""

    language: str
    tone: str
    narration: str
    lines: Sequence[RewriteLine]
    image_prompt: str
    previous_text: str
    next_text: str


class RewrittenScene(BaseModel):
    """A rewrite suggestion; nothing changes until the user applies it."""

    narration: str = Field(
        default="",
        max_length=5000,
        description="Narration projects: the new spoken text in the series language. "
        "Episodes: empty.",
    )
    lines: list[str] = Field(
        default_factory=list,
        description="Episodes: the new text of every dialogue line, in order, one per "
        "existing line (the speakers stay). Narration projects: empty.",
    )
    image_prompt: str = Field(
        min_length=1,
        max_length=5000,
        description="In English: the visual description, updated only if the rewrite "
        "changes what the scene shows.",
    )

    @model_validator(mode="after")
    def _check_shape(self, info: ValidationInfo) -> Self:
        count = (info.context or {}).get(REWRITE_LINE_COUNT_CONTEXT)
        if count is None:
            return self
        if count == 0:
            if not self.narration.strip() or self.lines:
                raise ValueError("A narration scene's rewrite has narration and no lines.")
        elif len(self.lines) != count or any(not line.strip() for line in self.lines):
            raise ValueError(f"An episode scene's rewrite has exactly {count} non-empty lines.")
        return self


# Own script (§8 "Stage 1"): the user's words split into scenes; the writer adds only the
# image prompts, one per scene.
IMAGE_PROMPT_COUNT_CONTEXT = "image_prompt_count"


class ScenePicture(BaseModel):
    """M33: one scene's picture of a script the user wrote: the image prompt as parts and
    the recurring subjects it shows."""

    image: ImagePromptParts
    subject_names: list[str] = Field(default_factory=list, description=_SUBJECT_NAMES_DESCRIPTION)
    character_names: list[str] = Field(
        default_factory=list, description=_CHARACTER_NAMES_DESCRIPTION
    )
    has_background_crowd: bool = Field(default=False, description=_BACKGROUND_CROWD_DESCRIPTION)


class GeneratedImagePrompts(BaseModel):
    recurring_subjects: list[RecurringSubject] = Field(
        default_factory=list, max_length=MAX_RECURRING_SUBJECTS, description=_SUBJECTS_DESCRIPTION
    )
    scenes: list[ScenePicture] = Field(
        description="Exactly one picture per scene, in order, with no text, captions, or "
        "logos in the image."
    )

    @model_validator(mode="before")
    @classmethod
    def _accept_plain_prompts(cls, data: object) -> object:
        """A list of plain prompts (`image_prompts`) becomes the scenes' subject parts."""
        if isinstance(data, dict) and "scenes" not in data and "image_prompts" in data:
            data = dict(data)
            data["scenes"] = [
                _plain_prompt_as_parts({"image_prompt": text}) for text in data.pop("image_prompts")
            ]
        return data

    @model_validator(mode="after")
    def _check_count(self, info: ValidationInfo) -> Self:
        count = (info.context or {}).get(IMAGE_PROMPT_COUNT_CONTEXT)
        prompts = self.image_prompts()
        if count is not None and (
            len(prompts) != count or any(not prompt.strip() for prompt in prompts)
        ):
            raise ValueError(f"Write exactly {count} non-empty image prompts.")
        check_recurring_subjects(
            self.recurring_subjects, [scene.subject_names for scene in self.scenes]
        )
        check_scene_characters([scene.character_names for scene in self.scenes], info)
        return self

    def image_prompts(self) -> list[str]:
        return [scene.image.joined() for scene in self.scenes]


def validate_image_prompts(
    raw_json: str, count: int, cast_names: Sequence[str] = ()
) -> GeneratedImagePrompts:
    return GeneratedImagePrompts.model_validate_json(
        raw_json, context={IMAGE_PROMPT_COUNT_CONTEXT: count, CAST_NAMES_CONTEXT: list(cast_names)}
    )


# Publish kit (§8 "Publish kit"): what a video needs to be posted.
PUBLISH_SCENE_COUNT_CONTEXT = "publish_scene_count"
MAX_PUBLISH_TAGS = 15


class GeneratedChapter(BaseModel):
    first_scene: int = Field(ge=1, description="The 1-based number of the chapter's first scene.")
    title: str = Field(min_length=1, max_length=100, description="A short chapter title.")


class GeneratedPublishKit(BaseModel):
    title: str = Field(
        min_length=1, max_length=100, description="The video title, in the language."
    )
    description: str = Field(
        min_length=1,
        max_length=4000,
        description="The video description in the language: 2 to 4 short paragraphs, "
        "no timestamps.",
    )
    tags: list[str] = Field(description="Search tags in the language, most relevant first.")
    chapters: list[GeneratedChapter] = Field(
        description="3 to 6 chapters grouping consecutive scenes, the first starting at scene 1."
    )

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo) -> Self:
        self.tags = [tag.strip() for tag in self.tags if tag.strip()][:MAX_PUBLISH_TAGS]
        count = (info.context or {}).get(PUBLISH_SCENE_COUNT_CONTEXT)
        if count is not None and any(chapter.first_scene > count for chapter in self.chapters):
            raise ValueError(f"Chapters start at scenes 1 to {count}.")
        return self


def validate_publish_kit(raw_json: str, scene_count: int) -> GeneratedPublishKit:
    return GeneratedPublishKit.model_validate_json(
        raw_json, context={PUBLISH_SCENE_COUNT_CONTEXT: scene_count}
    )


# Dubbing (§8 "Dubbing"): every scene's narration in another language, one for one.
TRANSLATION_COUNT_CONTEXT = "translation_count"


class GeneratedTranslations(BaseModel):
    texts: list[str] = Field(description="Each text translated, in the same order.")

    @model_validator(mode="after")
    def _check_count(self, info: ValidationInfo) -> Self:
        count = (info.context or {}).get(TRANSLATION_COUNT_CONTEXT)
        if count is not None and (
            len(self.texts) != count or any(not text.strip() for text in self.texts)
        ):
            raise ValueError(f"Translate exactly {count} texts, none empty.")
        return self


def validate_translations(raw_json: str, count: int) -> GeneratedTranslations:
    return GeneratedTranslations.model_validate_json(
        raw_json, context={TRANSLATION_COUNT_CONTEXT: count}
    )


class UrlFetcher(Protocol):
    """Reads a public web page as plain text (an article to base a script on)."""

    async def fetch_text(self, url: str) -> str: ...


def validate_scene_rewrite(raw_json: str, line_count: int) -> RewrittenScene:
    """`line_count` 0 for a narration scene; otherwise the episode scene's number of lines."""
    return RewrittenScene.model_validate_json(
        raw_json, context={REWRITE_LINE_COUNT_CONTEXT: line_count}
    )


def validate_character_draft(raw_json: str, existing_names: Sequence[str]) -> CharacterDraft:
    return CharacterDraft.model_validate_json(
        raw_json, context={EXISTING_NAMES_CONTEXT: list(existing_names)}
    )


@dataclass(frozen=True)
class VoiceProfile:
    """A prebuilt voice offered to the voice ranker: Google's one-word description plus our
    own gender and tone (unverified until someone has listened), and whether someone in the
    series already speaks with it."""

    name: str
    description: str
    gender: str
    tone: str
    is_used: bool


@dataclass(frozen=True)
class CharacterBrief:
    """What the voice ranker knows about a character."""

    name: str
    personality: str
    visual_description: str
    voice_style: str


class SuggestedVoice(BaseModel):
    voice_name: str = Field(description="A voice name exactly as listed.")
    reason: str = Field(
        min_length=1, max_length=300, description="One line in the series language: why it fits."
    )


class VoiceSuggestions(BaseModel):
    """The best voices for a character, best first, and one line for each to speak.
    Validate with the offered voices, the count, and the sample limit in the context
    (`validate_voice_suggestions`)."""

    suggestions: list[SuggestedVoice] = Field(min_length=1)
    sample_text: str = Field(
        min_length=1,
        description="One short line the character would say, in the series language.",
    )

    @model_validator(mode="after")
    def _check_voices(self, info: ValidationInfo) -> Self:
        context = info.context or {}
        count = context.get(SUGGESTION_COUNT_CONTEXT)
        if count is not None and len(self.suggestions) != count:
            raise ValueError(f"Expected exactly {count} suggestions, got {len(self.suggestions)}.")
        names = [item.voice_name for item in self.suggestions]
        if len(set(names)) != len(names):
            raise ValueError(f"Suggested voices repeat: {names}.")
        offered = context.get(VOICE_NAMES_CONTEXT)
        if offered is not None:
            unknown = sorted(set(names) - set(offered))
            if unknown:
                raise ValueError(f"Unknown voices: {unknown}.")
        max_chars = context.get(SAMPLE_MAX_CHARS_CONTEXT)
        if max_chars is not None and len(self.sample_text.strip()) > max_chars:
            raise ValueError(f"The sample line is longer than {max_chars} characters.")
        return self


def validate_voice_suggestions(
    raw_json: str, *, voice_names: Sequence[str], count: int, sample_max_chars: int
) -> VoiceSuggestions:
    return VoiceSuggestions.model_validate_json(
        raw_json,
        context={
            VOICE_NAMES_CONTEXT: list(voice_names),
            SUGGESTION_COUNT_CONTEXT: count,
            SAMPLE_MAX_CHARS_CONTEXT: sample_max_chars,
        },
    )


MAX_MOTION_PROMPT_LENGTH = 1200


MAX_AMBIENCE_PROMPT_LENGTH = 300


# M33 Q6: the end state of a scene's shot (the end frame's instruction).
MAX_END_STATE_LENGTH = 300


class GeneratedMotionPrompt(BaseModel):
    motion_prompt: str = Field(
        min_length=1,
        max_length=MAX_MOTION_PROMPT_LENGTH,
        description="English, one paragraph of 40-80 words: what moves in the shot, starting "
        "from the image (action, secondary motion, camera).",
    )
    ambience_prompt: str = Field(
        max_length=MAX_AMBIENCE_PROMPT_LENGTH,
        description="English, one sentence: two or three quiet, natural sounds of the place "
        "(no voices, no music); M27, the input of a generated ambience (M31).",
    )
    end_state: str = Field(
        default="",
        max_length=MAX_END_STATE_LENGTH,
        description="M33: English, one sentence: the last frame of the shot, only when the "
        "request asks for it; empty otherwise.",
    )


@dataclass(frozen=True)
class GeneratedImage:
    """Image bytes in the provider's own format; also used to pass a reference image."""

    data: bytes
    mime_type: str


@dataclass(frozen=True)
class SynthesizedAudio:
    audio_mp3: bytes
    subtitles_srt: str
    # M28: real word timings when the engine reports them (ElevenLabs); None otherwise.
    words: tuple[TimedWord, ...] | None = None
    # The exact length when the engine knows it (Gemini: its WAV's; the placeholder: the
    # silence it made); None: the stored file is measured.
    duration_ms: int | None = None


@dataclass(frozen=True)
class GeneratedAudio:
    """Audio bytes with their mime type, e.g. the speech that drives a lip-sync clip (M25)."""

    data: bytes
    mime_type: str


@dataclass(frozen=True)
class Voice:
    """`short_name` is the voice ID passed to `synthesize`; `gender` is None when unknown."""

    short_name: str
    locale: str
    gender: str | None
    friendly_name: str
    description: str = ""
    # M28: a free sample the provider hosts (ElevenLabs), an absolute https URL.
    preview_url: str | None = None


@dataclass(frozen=True)
class MotionScene:
    """What the motion prompt writer knows about one scene."""

    scene_number: int
    image: "GeneratedImage"
    image_prompt: str
    # Who speaks when: the off-screen narration, or the dialogue lines with their times in
    # the scene and whether the speaker is in the picture (`describe_speech`).
    speech: str
    characters: Sequence[CastMember]
    clip_seconds: int
    # "talking", "closed", or "lip_sync" (M25: the lips follow the voice, never described).
    mouth_motion: str
    tone: str
    # M33 "Fix the motion prompt": what the check of the previous clip found, to avoid.
    problems: Sequence[str] = ()
    # M33 Q6: the clip ends on an end frame; the writer also writes its `end_state`.
    wants_end_state: bool = False


# Character regions (M26): where each character shown is in a scene image. Gemini's own
# box format: [ymin, xmin, ymax, xmax] normalized to 0-1000.
REGION_SCALE = 1000
REGION_NAMES_CONTEXT = "region_names"


@dataclass(frozen=True)
class RegionScene:
    """What the region finder gets: the image and the characters it should show."""

    image: "GeneratedImage"
    characters: Sequence[CastMember]


class DetectedRegion(BaseModel):
    name: str = Field(description="The character's name exactly as listed.")
    is_visible: bool = Field(description="Whether the character can be seen in the image.")
    box_2d: list[int] = Field(
        description="The box around the character's whole visible figure, head included: "
        "[ymin, xmin, ymax, xmax] normalized to 0-1000; [0, 0, 0, 0] when not visible.",
        min_length=4,
        max_length=4,
    )

    def box(self) -> tuple[int, int, int, int] | None:
        """The box, or None when the character is not visible (or the box is empty)."""
        ymin, xmin, ymax, xmax = self.box_2d
        if not self.is_visible or ymax <= ymin or xmax <= xmin:
            return None
        return ymin, xmin, ymax, xmax


class DetectedRegions(BaseModel):
    regions: list[DetectedRegion] = Field(
        description="Exactly one entry per listed character, in the listed order."
    )

    @model_validator(mode="after")
    def _check_names(self, info: ValidationInfo) -> Self:
        names = (info.context or {}).get(REGION_NAMES_CONTEXT)
        if names is not None:
            check_regions(self.regions, names)
        return self

    def box_of(self, name: str) -> tuple[int, int, int, int] | None:
        wanted = name.strip().casefold()
        return next(
            (region.box() for region in self.regions if region.name.strip().casefold() == wanted),
            None,
        )


def check_regions(regions: Sequence[DetectedRegion], names: Sequence[str]) -> None:
    """Raise ValueError unless there is exactly one valid region per listed name."""
    wanted = [str(name).casefold() for name in names]
    found = [region.name.strip().casefold() for region in regions]
    if sorted(found) != sorted(wanted):
        raise ValueError(f"Give exactly one region for each of: {', '.join(names)}.")
    for region in regions:
        if any(not 0 <= value <= REGION_SCALE for value in region.box_2d):
            raise ValueError(f"Box values are 0 to {REGION_SCALE}.")
        if region.is_visible and region.box() is None:
            raise ValueError("A visible character's box needs ymin < ymax and xmin < xmax.")


def validate_regions(raw_json: str, names: Sequence[str]) -> DetectedRegions:
    return DetectedRegions.model_validate_json(
        raw_json, context={REGION_NAMES_CONTEXT: list(names)}
    )


# M33: a beat sheet written before the script; the script then follows it scene by scene.
OUTLINE_SCENE_COUNT_CONTEXT = "outline_scene_count"
MIN_OUTLINE_BEATS = 2
MAX_OUTLINE_BEATS = 4


@dataclass(frozen=True)
class OutlineBrief:
    """What the outline is written from: the script request without the speech limits."""

    topic: str
    language: str
    scene_count: int
    target_duration_seconds: int
    # Episodes: the cast and the series; narration projects leave them empty.
    cast: Sequence[CastMember] = ()
    world_description: str = ""
    tone: str = ""
    target_audience: str = ""
    previously: Sequence[EpisodeRecap] = ()
    source_text: str | None = None
    is_episode: bool = False


class StoryOutline(BaseModel):
    hook: str = Field(
        description="English, one sentence: what makes the viewer stay in the first seconds."
    )
    beats: list[str] = Field(
        min_length=MIN_OUTLINE_BEATS,
        max_length=MAX_OUTLINE_BEATS,
        description="English, 2-4 sentences in order: the turns of the story or argument.",
    )
    landing: str = Field(
        description="English, one sentence: the payoff, takeaway, or call to action at the end."
    )
    scenes: list[str] = Field(
        description="English, exactly one line per scene, in order: the scene's one main "
        "visible action and how it ends."
    )

    @model_validator(mode="after")
    def _check_scenes(self, info: ValidationInfo) -> Self:
        count = (info.context or {}).get(OUTLINE_SCENE_COUNT_CONTEXT)
        if count is not None and len(self.scenes) != count:
            raise ValueError(f"Write exactly {count} scene lines (got {len(self.scenes)}).")
        if any(not line.strip() for line in [self.hook, self.landing, *self.beats, *self.scenes]):
            raise ValueError("Every outline line needs text.")
        return self


def validate_outline(raw_json: str, scene_count: int) -> StoryOutline:
    return StoryOutline.model_validate_json(
        raw_json, context={OUTLINE_SCENE_COUNT_CONTEXT: scene_count}
    )


# M32: a second pass over a new script (`SCRIPT_REVIEW_PASS`).
@dataclass(frozen=True)
class ScriptBrief:
    """What the reviewer checks a draft against: the request the writer had."""

    topic: str
    language: str
    target_duration_seconds: int
    words_per_second: float
    cast: Sequence[CastMember] = ()
    # M34: a narration project may have a cast too (library characters, visual only).
    is_episode: bool = False


SCRIPT_SCENE_COUNT_CONTEXT = "script_scene_count"


def check_same_scene_count(scene_count: int, info: ValidationInfo) -> None:
    wanted = (info.context or {}).get(SCRIPT_SCENE_COUNT_CONTEXT)
    if wanted is not None and scene_count != wanted:
        raise ValueError(f"Keep exactly {wanted} scenes (got {scene_count}).")


class ReviewedScript(GeneratedScript):
    @model_validator(mode="after")
    def _check_count(self, info: ValidationInfo) -> Self:
        check_same_scene_count(len(self.scenes), info)
        return self


class ReviewedEpisodeScript(GeneratedEpisodeScript):
    @model_validator(mode="after")
    def _check_count(self, info: ValidationInfo) -> Self:
        check_same_scene_count(len(self.scenes), info)
        return self


def validate_reviewed_script(
    raw_json: str, scene_count: int, cast_names: Sequence[str] = ()
) -> ReviewedScript:
    return ReviewedScript.model_validate_json(
        raw_json,
        context={SCRIPT_SCENE_COUNT_CONTEXT: scene_count, CAST_NAMES_CONTEXT: list(cast_names)},
    )


def validate_written_script(raw_json: str, cast_names: Sequence[str]) -> WrittenScript:
    """M34: a narration script whose scenes show only the given cast (none: no one)."""
    return WrittenScript.model_validate_json(
        raw_json, context={CAST_NAMES_CONTEXT: list(cast_names)}
    )


def validate_reviewed_episode_script(
    raw_json: str, scene_count: int, cast_names: Sequence[str]
) -> ReviewedEpisodeScript:
    return ReviewedEpisodeScript.model_validate_json(
        raw_json,
        context={SCRIPT_SCENE_COUNT_CONTEXT: scene_count, CAST_NAMES_CONTEXT: list(cast_names)},
    )


# M32: a generated scene image checked before approval, with the shown characters' boxes.
ImageIssueCode = Literal[
    "character_count",
    "faces_hidden",
    "text_in_image",
    "style_mismatch",
    # M33
    "anatomy",
    "physics",
    "identity",
    "composition",
    # M36: a prop or event the scene's words name that the image does not show (minor).
    "missing_prop",
    # M37: one character (or none) and a large empty area or an open doorway at an edge,
    # where a video model brings a stranger in (minor).
    "open_edge",
    "other",
]
IssueSeverity = Literal["minor", "major"]
MAX_IMAGE_ISSUES = 6
# M33: identity references sent with an image check, at most.
MAX_REVIEW_REFERENCES = 2


@dataclass(frozen=True)
class SpeechCheckRequest:
    """M33: what the speech check gets: the spoken file and its language."""

    audio: bytes
    mime_type: str
    language: str
    # What the voice was asked to say. Never sent to the model (the transcript must not be
    # biased by it); the placeholder echoes it.
    expected_text: str


class SpeechTranscript(BaseModel):
    transcript: str = Field(
        description="Every word heard, in order, in the spoken language; numbers, dates, "
        "and units written out as words; no notes or labels."
    )


# M33: a generated clip checked from frames spread over it. Never regenerates a clip.
ClipIssueCode = Literal[
    "face_morph",
    "identity_drift",
    "anatomy",
    "object_vanishes",
    "motion_mismatch",
    "frozen",
    "flicker",
    # M37: a person, hand, or arm not in the first frame appears later (always major).
    "intruder",
    "other",
]
# M37: frames every CLIP_REVIEW_STEP_SECONDS from 0 up to the scene's cut point, at most
# CLIP_REVIEW_FRAMES (a longer clip spreads them evenly); M33 took 6 over the whole clip.
CLIP_REVIEW_FRAMES = 17
CLIP_REVIEW_STEP_SECONDS = 0.5
MAX_CLIP_ISSUES = 6


@dataclass(frozen=True)
class ClipFrame:
    """One frame of a checked clip and when it is seen."""

    seconds: float
    image: "GeneratedImage"


@dataclass(frozen=True)
class ClipReviewScene:
    """What the clip check gets: the image the clip starts from, the motion it should
    show, the characters it shows, and frames spread over it."""

    image: "GeneratedImage"
    motion_prompt: str
    frames: Sequence[ClipFrame]
    characters: Sequence[CastMember] = ()


class ClipIssue(BaseModel):
    code: ClipIssueCode = Field(
        description="'face_morph' (a face melts or changes shape), 'identity_drift' (a "
        "character or object turns into another look over the clip), 'anatomy' (hands, "
        "limbs, bodies), 'object_vanishes' (something appears or disappears without "
        "cause), 'motion_mismatch' (not the asked motion, or too slow for it), 'frozen' "
        "(nothing moves), "
        "'flicker' (flashing, jumping, or boiling detail), 'intruder' (a person, hand, or arm "
        "that is not in frame 0 appears later), or 'other'."
    )
    detail: str = Field(description="One short English sentence: what goes wrong, and where.")
    severity: IssueSeverity = Field(
        description="'major' when a viewer would notice it at once and the clip should be "
        "made again; 'minor' for a small flaw."
    )
    frame: int = Field(
        ge=0,
        description="The number of the frame (0 is the first one sent) where it is seen best.",
    )


class ClipReview(BaseModel):
    issues: list[ClipIssue] = Field(
        default_factory=list,
        max_length=MAX_CLIP_ISSUES,
        description="Only real problems a viewer would notice; empty when the clip is fine.",
    )
    # M37: how many people can be seen in each frame (a hand or arm without its body counts
    # as one), in frame order; the server reports an `intruder` when a later frame has more
    # than frame 0.
    people_counts: list[int] = Field(
        default_factory=list,
        max_length=CLIP_REVIEW_FRAMES,
        description="One number per frame, in order: the people that can be seen in it "
        "(a hand or arm whose body is not in the picture counts as one person).",
    )
    is_entrance_asked: bool = Field(
        default=False,
        description="True only when the motion asked for someone to enter, appear, or join.",
    )


@dataclass(frozen=True)
class ReviewReference:
    """M33: an approved image the checked one must match (what it shows, then the image)."""

    label: str
    image: "GeneratedImage"


@dataclass(frozen=True)
class ImageReviewScene:
    """What the image check gets: the image, what it should show, and how."""

    image: "GeneratedImage"
    scene_description: str
    style_prompt: str
    # Episode scenes: the characters it should show (their boxes are found too).
    characters: Sequence[CastMember] = ()
    # The characters whose faces must be visible (dialogue on screen).
    speakers: Sequence[str] = ()
    # M33: the recurring subjects it shows (name, fixed description), and approved images
    # of them or of the characters (at most MAX_REVIEW_REFERENCES) for `identity`.
    subjects: Sequence[tuple[str, str]] = ()
    references: Sequence[ReviewReference] = ()
    # M36: what is said in the scene (narration, or the lines), for `missing_prop`.
    story: str = ""
    # Release 1.9: a crowd far behind the main subjects is allowed (not `character_count`).
    has_background_crowd: bool = False
    # Release 1.9: numbers and names printed on clothing are allowed (not `text_in_image`).
    allow_kit_text: bool = False


class ImageIssue(BaseModel):
    code: ImageIssueCode = Field(
        description="'character_count' (characters missing or extra), 'faces_hidden' (a "
        "speaker's face is turned away or hidden), 'text_in_image' (letters, captions, a "
        "watermark), 'style_mismatch' (not the requested style), 'anatomy' (hands, "
        "fingers, limbs), 'physics' (objects that cannot be), 'identity' (a character or "
        "recurring subject unlike its reference), 'composition' (no room for the action, "
        "the subject cut at the edge), 'missing_prop' (a prop or event the scene's words "
        "name is not shown), 'open_edge' (one character or none, and a large empty area or "
        "an open doorway at a frame edge), or 'other'."
    )
    detail: str = Field(description="One short English sentence: what is wrong, and where.")
    severity: IssueSeverity = Field(
        description="'major' when a viewer would notice it at once and the image should be "
        "fixed; 'minor' for a small flaw."
    )


class ImageReview(BaseModel):
    issues: list[ImageIssue] = Field(
        default_factory=list,
        max_length=MAX_IMAGE_ISSUES,
        description="Only real problems a viewer would notice; empty when the image is fine.",
    )
    regions: list[DetectedRegion] = Field(
        default_factory=list,
        description="Exactly one entry per listed character, in the listed order; empty when "
        "no character is listed.",
    )

    @model_validator(mode="after")
    def _check_regions(self, info: ValidationInfo) -> Self:
        names = (info.context or {}).get(REGION_NAMES_CONTEXT)
        if names is not None:
            check_regions(self.regions, names)
        return self

    def detected(self) -> DetectedRegions:
        return DetectedRegions(regions=self.regions)


def validate_image_review(raw_json: str, names: Sequence[str]) -> ImageReview:
    return ImageReview.model_validate_json(raw_json, context={REGION_NAMES_CONTEXT: list(names)})


class DesignDescription(BaseModel):
    """M34b: a character's look written from its approved main design."""

    visual_description: str = Field(
        min_length=1,
        max_length=MAX_VISUAL_DESCRIPTION_LENGTH,
        description="In English: build, face, hair, clothes, colours, markings; no art "
        "style, pose, background, or name.",
    )


class TextProvider(Protocol):
    async def write_outline(self, *, brief: OutlineBrief) -> StoryOutline:
        """M33: the beat sheet a script is then written from: the hook, 2-4 beats, the
        landing, and one line per scene (its one visible action and how it ends)."""
        ...

    async def generate_script(
        self,
        *,
        topic: str,
        language: str,
        scene_count: int,
        target_duration_seconds: int,
        source_text: str | None = None,
        words_per_second: float = DEFAULT_WORDS_PER_SECOND,
        outline: StoryOutline | None = None,
        cast: Sequence[CastMember] = (),
    ) -> GeneratedScript:
        """M34: `cast` are the library characters a scene's image may show (visual only);
        each scene names the ones it shows."""
        ...

    async def review_script(self, *, draft: GeneratedScript, brief: ScriptBrief) -> GeneratedScript:
        """M32: the draft checked and corrected (hook, speech length, natural language,
        image prompts), the same number of scenes."""
        ...

    async def review_episode_script(
        self, *, draft: GeneratedEpisodeScript, brief: ScriptBrief
    ) -> GeneratedEpisodeScript:
        """M32: an episode draft checked and corrected (as `review_script`, plus each
        character's voice and the shot plan), the same scenes and cast rules."""
        ...

    async def review_scene_image(self, *, scene: ImageReviewScene) -> ImageReview:
        """M32 (multimodal): what is wrong with a generated scene image, and where each
        listed character is (as `detect_character_regions`), in one call."""
        ...

    async def transcribe_speech(self, *, request: SpeechCheckRequest) -> SpeechTranscript:
        """M33 (multimodal): what a generated speech file says, word for word."""
        ...

    async def review_clip(self, *, scene: ClipReviewScene) -> ClipReview:
        """M33 (multimodal): what goes wrong in a generated clip, from frames spread over
        it."""
        ...

    async def write_image_prompts(
        self,
        *,
        narrations: Sequence[str],
        topic: str,
        language: str,
        cast: Sequence[CastMember] = (),
    ) -> GeneratedImagePrompts:
        """One English picture per scene of a script the user wrote themselves (M33: as
        parts, with the recurring subjects; M34: the cast members each shows)."""
        ...

    async def write_publish_kit(
        self, *, title: str, topic: str, language: str, scenes: Sequence[str]
    ) -> GeneratedPublishKit:
        """A title, description, tags, and chapters for posting the finished video."""
        ...

    async def translate_texts(
        self, *, texts: Sequence[str], source_language: str, target_language: str
    ) -> list[str]:
        """Each spoken text in the target language, about as long, in the same order."""
        ...

    async def english_image_texts(self, *, texts: Sequence[str], names: Sequence[str]) -> list[str]:
        """M34b: the same image prompts (or look descriptions) with every non-English word
        translated into English and everything else kept word for word; `names` stay."""
        ...

    async def generate_episode_script(
        self,
        *,
        topic: str,
        language: str,
        scene_count: int,
        target_duration_seconds: int,
        cast: Sequence[CastMember],
        world_description: str,
        tone: str,
        target_audience: str,
        previously: Sequence[EpisodeRecap] = (),
        source_text: str | None = None,
        words_per_second: float = DEFAULT_WORDS_PER_SECOND,
        outline: StoryOutline | None = None,
    ) -> GeneratedEpisodeScript:
        """Scenes of dialogue lines for the given cast only (never new characters); line
        text in `language`, everything visual in English. `previously`: the series' earlier
        episodes, oldest first, so the story continues them."""
        ...

    async def draft_character(
        self,
        *,
        phrase: str,
        language: str,
        world_description: str,
        tone: str,
        target_audience: str,
        style_prompt: str,
        existing: Sequence[CastMember],
    ) -> CharacterDraft:
        """A character from a name or short phrase in `language` that fits the series and
        differs from `existing` (never one of their names)."""
        ...

    async def rewrite_scene(self, *, scene: SceneToRewrite, instruction: str) -> RewrittenScene:
        """The scene rewritten as `instruction` asks (in the series language; the image
        prompt in English): a narration scene's text, or an episode scene's lines one for
        one with the same speakers."""
        ...

    async def write_motion_prompt(self, *, scene: MotionScene) -> GeneratedMotionPrompt:
        """What moves in the scene's clip, written from its approved image (multimodal)."""
        ...

    async def detect_character_regions(self, *, scene: RegionScene) -> DetectedRegions:
        """Where each listed character is in the image (M26, multimodal): one box per
        character, or not visible."""
        ...

    async def describe_character_photos(
        self,
        *,
        name: str,
        photos: Sequence[GeneratedImage],
        language: str,
        style_prompt: str,
        existing: Sequence[CastMember],
    ) -> CharacterDraft:
        """M29 (multimodal): a character drawn from the user's photos of it: an English
        `visual_description` of what the photos show, and a personality and voice style
        that fit; `name` is what the user calls it (kept)."""
        ...

    async def describe_character_design(
        self, *, name: str, design: GeneratedImage
    ) -> DesignDescription:
        """M34b (multimodal): the English look of a character from its approved main design,
        free of art style words, for a character whose description is missing."""
        ...

    async def suggest_voices(
        self,
        *,
        character: CharacterBrief,
        language: str,
        tone: str,
        target_audience: str,
        voices: Sequence[VoiceProfile],
        count: int,
        sample_max_chars: int,
    ) -> VoiceSuggestions:
        """The `count` best of `voices` for the character, best first, each with a reason
        in `language`, and one in-character line (at most `sample_max_chars`) to speak."""
        ...


class ImageProvider(Protocol):
    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        """`reference_image` is a scene reference for consistency (narration: scene 1);
        `character_references` are character design views (episodes, turnarounds), at
        most the model's limit; `style_references` are the series' style images, sent
        after them. `scene_number` (1-based) is only for labelling placeholders; real
        models ignore it."""
        ...


class TtsProvider(Protocol):
    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        """Speak `text` with `voice`, which is chosen per call (a project voice today, a
        character's voice later): any voice ID the provider accepts. `style` is a delivery
        instruction for this call (e.g. "calm, medium pace"); providers without style
        control ignore it."""
        ...

    async def list_voices(self, *, language: str | None = None) -> list[Voice]: ...

    def is_valid_voice(self, voice: str) -> bool:
        """Whether `voice` has the shape of a voice ID of this provider (no network call)."""
        ...


class VoiceDesigner(Protocol):
    """Voice Design: stored voices made from a description (CLAUDE.md §8)."""

    async def create_voice(self, *, prompt: str) -> str:
        """Create a stored voice from `prompt`; returns its `voice_...` ID."""
        ...

    async def delete_voice(self, voice_id: str) -> None:
        """Delete a stored voice on the provider. A voice that is already gone counts as
        deleted (no error)."""
        ...

    async def has_voice(self, voice_id: str) -> bool:
        """Whether this key's project has the stored voice (a free read; False when the
        provider answers 404). M22: a designed voice exists only in the Google project of
        the key that made it."""
        ...


class KeyValidator(Protocol):
    """Checks a user's API key with a free call before it is saved (M22)."""

    async def validate(self, api_key: SecretStr) -> None:
        """Returns when the provider accepts the key. Raises `ProviderPermanentError` when
        it rejects it (`details["status_code"]` 400, 401, or 403) and
        `ProviderTransientError` when it cannot be reached. Never puts the key in an error."""
        ...


# --- Video (Animation stage, M17) ------------------------------------------------------------


@dataclass(frozen=True)
class VideoCapabilities:
    """What a provider makes at a resolution."""

    model: str
    # Allowed segment lengths in seconds, e.g. (4, 6, 8). An `exact_length` provider makes
    # any length up to `max_seconds`; its tuple is just `(max_seconds,)`.
    segment_seconds: tuple[int, ...]
    fps: int
    # M25: a segment of exactly the requested length in whole frames (no fixed lengths).
    exact_length: bool = False
    # M25: the clip follows `VideoRequest.driving_audio` (lip-sync); one segment only.
    supports_audio_driven: bool = False
    # The longest segment (`exact_length`); 0 means the longest of `segment_seconds`.
    max_seconds: int = 0

    @property
    def longest_seconds(self) -> int:
        return self.max_seconds or max(self.segment_seconds)


# InfiniteTalk multi takes at most four voices (audio_1 ... audio_4).
MAX_LIP_SYNC_SPEAKERS = 4


@dataclass(frozen=True)
class SpeakerInput:
    """One voice of a lip-sync clip with several characters (M26): that character's lines
    on the scene's timeline (silence elsewhere) and the white-on-black mask of its part of
    the image (at the image's size)."""

    audio: GeneratedAudio
    mask: GeneratedImage


# M37: GPU time of a clip with NAG on, against without (an estimate until it is measured).
NAG_GPU_FACTOR = 1.10


@dataclass(frozen=True)
class VideoNag:
    """M37: Normalized Attention Guidance of a clip: what the sampler steers away from,
    inside its cross-attention (a negative prompt does nothing at cfg 1)."""

    prompt: str
    scale: float = 11.0
    tau: float = 2.5
    alpha: float = 0.25


@dataclass(frozen=True)
class VideoRequest:
    """One segment: image-to-video from `first_frame`."""

    first_frame: GeneratedImage
    prompt: str
    negative_prompt: str
    duration_seconds: int
    aspect_ratio: AspectRatio
    resolution: VideoResolution
    # M25, `exact_length` providers: the segment's exact length (rounded up to whole frames
    # by the provider); `duration_seconds` is then that length rounded up to whole seconds.
    exact_duration_ms: int | None = None
    # M25, audio-driven providers: the speech the lips follow, as long as the segment.
    driving_audio: GeneratedAudio | None = None
    # M26, several characters in the picture: one voice per character, each with the mask
    # of its part of the frame (instead of `driving_audio`), and the background mask.
    speakers: tuple["SpeakerInput", ...] = ()
    background_mask: GeneratedImage | None = None
    # M33 Q6: the frame the segment ends on (Wan's first-and-last frame); only the last
    # segment of a clip whose scene has an approved end frame. Other engines ignore it.
    last_frame: GeneratedImage | None = None
    # M37: the sampler's seed (None: the worker picks one) and negative guidance (RunPod
    # engines only; others ignore both).
    seed: int | None = None
    nag: VideoNag | None = None


@dataclass(frozen=True)
class ComputeUsage:
    """What a generation billed by compute time used (M25, RunPod): the worker's delay
    (queue and cold start) and execution, as the provider reports them. RunPod also bills a
    worker's idle time, which it does not report: the ledger can stay below the invoice.
    `is_estimated`: the provider no longer reported the times (its result expired); the
    usage is the estimate the clip was priced with."""

    delay_ms: int
    execution_ms: int
    is_estimated: bool = False

    @property
    def billed_ms(self) -> int:
        return max(0, self.delay_ms) + max(0, self.execution_ms)


@dataclass(frozen=True)
class VideoPollResult:
    """`pending` while the provider works; `done` when the video can be downloaded;
    `failed` with the provider's reason. `usage`: for a provider billed by compute time
    (M25), what the generation used, also when it failed after running (billed); None for
    a free provider."""

    state: Literal["pending", "done", "failed"]
    error: str | None = None
    usage: ComputeUsage | None = None
    # M36: while pending, the provider's own state (RunPod `IN_QUEUE` / `IN_PROGRESS`) and how
    # long it has run, for the queue's ETA; None when the provider does not say.
    provider_status: str | None = None
    execution_ms: int | None = None


@dataclass(frozen=True)
class GeneratedVideo:
    data: bytes
    mime_type: str


class VideoProvider(Protocol):
    """Image-to-video as a long-running operation: start once, poll, download. A fal.ai
    adapter (queue request id, status, result URL) fits the same calls."""

    @property
    def name(self) -> VideoProviderName: ...

    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities:
        """The model and allowed segment lengths at `resolution`."""
        ...

    async def start(self, request: VideoRequest) -> str:
        """Start one paid generation; returns its operation name. Never retried on a
        timeout or 5xx: the generation may already have started."""
        ...

    async def poll(self, operation_name: str) -> VideoPollResult: ...

    async def download(self, operation_name: str) -> GeneratedVideo: ...

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        """Stop a generation we gave up on (our timeout, a failed poll), so it is not billed
        any longer; returns what it used when the provider bills compute time (M25). Best
        effort: never raises. A provider with nothing to stop (the placeholder) does nothing."""
        ...


class ObjectStorage(Protocol):
    """Object storage (Cloudflare R2, S3 API) through which remote GPU workers receive their
    inputs and return their videos, as presigned URLs (M25). Keys are relative to the
    bucket. Built only by the factory."""

    def presign_get(self, key: str) -> str: ...

    def presign_put(self, key: str, content_type: str) -> str:
        """A URL the worker uploads to; the upload must send exactly `content_type`."""
        ...

    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def get(self, key: str) -> bytes | None:
        """The object, or None when it does not exist."""
        ...

    async def exists(self, key: str) -> bool: ...

    async def delete(self, key: str) -> None:
        """Delete the object; a missing object counts as deleted."""
        ...


# --- A clip's sound (M31) ---------------------------------------------------------------------


@dataclass(frozen=True)
class AmbienceRequest:
    """A finished clip (video only, as stored) and what its place sounds like (may be
    empty: the model works from the picture alone). `width_px` / `height_px`: the clip's
    size, from which the provider picks the size it reads frames at."""

    video: GeneratedVideo
    prompt: str
    negative_prompt: str
    duration_ms: int
    width_px: int
    height_px: int


@dataclass(frozen=True)
class GeneratedAmbience:
    """The sound in the provider's format (MMAudio: FLAC; ElevenLabs: MP3); the job
    converts it to AAC. `is_looped` (M31b): a seamless loop shorter than the clip, repeated
    to fill it."""

    data: bytes
    mime_type: str
    is_looped: bool = False


class AmbienceProvider(Protocol):
    """A clip's sound (foley) as a long-running operation, like `VideoProvider`: start
    once, poll, download, cancel. Built only by the factory."""

    @property
    def name(self) -> AmbienceProviderName: ...

    @property
    def model(self) -> str: ...

    async def start(self, request: AmbienceRequest) -> str:
        """Start one paid generation; returns its operation name. Never retried on a
        timeout or 5xx: the generation may already have started."""
        ...

    async def poll(self, operation_name: str) -> VideoPollResult: ...

    async def download(self, operation_name: str) -> GeneratedAmbience: ...

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        """As `VideoProvider.cancel`: best effort, never raises."""
        ...


# --- Music (M20) -----------------------------------------------------------------------------


@dataclass(frozen=True)
class GeneratedMusic:
    """Audio bytes in the provider's format (Lyria: MP3) and the model that made them."""

    data: bytes
    mime_type: str
    model: str


class MusicProvider(Protocol):
    """Instrumental music from a prompt (CLAUDE.md §5 "Sound: ambience and music"); built
    only by `create_music_provider`. A paid call reports its usage (`CostKind.music`)."""

    @property
    def model(self) -> str:
        """The model a generation uses (its price comes from GEMINI_PRICES)."""
        ...

    async def generate(self, *, prompt: str) -> GeneratedMusic: ...


# --- Sign-in (M21) ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Identity:
    """Who signed in, as the identity provider vouches for it."""

    # The provider's stable id (Google `sub`); None for the development sign-in.
    subject: str | None
    email: str
    is_email_verified: bool
    name: str
    picture_url: str | None


class IdentityProvider(Protocol):
    """An OpenID Connect sign-in (Google); built only by `create_identity_provider`."""

    async def authorization_redirect(self, request: Request, redirect_uri: str) -> Response:
        """Send the browser to the provider (state, nonce, and PKCE kept in the signed
        OAuth state cookie)."""
        ...

    async def identity_from_callback(self, request: Request) -> Identity:
        """Exchange the callback's code and verify the ID token; raises
        `ProviderPermanentError` when the sign-in failed or was refused."""
        ...


@dataclass(frozen=True)
class OutgoingEmail:
    """M50: one email as it is handed to the sender (`EmailSender`)."""

    # The provider's idempotency key: the message's id, so a second call is answered
    # with the first one's result instead of a second email.
    idempotency_key: str
    sender: str
    to: str
    reply_to: str
    subject: str
    html: str
    text: str
    headers: tuple[tuple[str, str], ...] = ()
    tags: tuple[tuple[str, str], ...] = ()


class EmailSender(Protocol):
    """M50: sends one email (Resend, or the placeholder that sends nothing); built only by
    `create_email_dispatcher`. Raises `ProviderTransientError` (safe to retry with the same
    idempotency key; `details.retry_after_seconds` when the provider said how long) or
    `ProviderPermanentError`; `EmailAlreadySent` when the key was used before."""

    name: str

    async def send(self, email: OutgoingEmail) -> str:
        """The provider's message id."""
        ...


@dataclass(frozen=True)
class RunpodBalance:
    """M50: the RunPod account's balance (`GET /v2/billing/balance`)."""

    amount_usd: float
    is_prepaid: bool


class RunpodBalanceReader(Protocol):
    """M50: reads the platform RunPod account's balance; None when it cannot be read."""

    async def read(self) -> RunpodBalance | None: ...
