"""Free, offline TextProvider for development: a deterministic script from templates.

The same inputs always give the same script. Narration (and episode dialogue) uses a
template for the requested language (by its primary subtag, e.g. `az` for `az-AZ`),
falling back to English; `image_prompt` is always English, as with the real provider. An
episode uses only the given cast; scene 1 opens with a narrator line.
"""

from collections.abc import Sequence

from pydantic import ValidationError

from app.db.enums import SceneShot
from app.errors import ProviderValidationError
from app.media.speech_check import strip_audio_tags
from app.providers.base import (
    DEFAULT_WORDS_PER_SECOND,
    MAX_CHARACTER_NAME_LENGTH,
    NARRATOR_SPEAKER,
    REGION_SCALE,
    CastMember,
    CharacterBrief,
    CharacterDraft,
    ClipReview,
    ClipReviewScene,
    DesignDescription,
    DetectedRegion,
    DetectedRegions,
    EpisodeRecap,
    GeneratedChapter,
    GeneratedEpisodeScene,
    GeneratedEpisodeScript,
    GeneratedImage,
    GeneratedImagePrompts,
    GeneratedLine,
    GeneratedMotionPrompt,
    GeneratedPublishKit,
    GeneratedScene,
    GeneratedScript,
    ImagePromptParts,
    ImageReview,
    ImageReviewScene,
    MotionScene,
    OutlineBrief,
    RecurringSubject,
    RegionScene,
    RewrittenScene,
    ScenePicture,
    SceneToRewrite,
    ScriptBrief,
    SpeechCheckRequest,
    SpeechTranscript,
    StoryOutline,
    SuggestedVoice,
    VoiceProfile,
    VoiceSuggestions,
    check_episode_cast,
)

_DEFAULT_LANGUAGE = "en"
_NARRATION_TEMPLATES = {
    "en": "Scene {number} of {count}. This part of the story is about {topic}.",
    "az": "Səhnə {number}, cəmi {count}. Hekayənin bu hissəsi {topic} haqqındadır.",
    "ru": "Сцена {number} из {count}. Эта часть истории посвящена теме: {topic}.",
    "tr": "Sahne {number} / {count}. Hikâyenin bu bölümü {topic} hakkında.",
}
# (narrator, first character, second character) line templates per language.
_DIALOGUE_TEMPLATES = {
    "en": (
        "Our story is about {topic}.",
        "Scene {number}: what do we know about {topic}?",
        "Let me explain, part {number} of {count}.",
    ),
    "az": (
        "Hekayəmiz {topic} haqqındadır.",
        "Səhnə {number}: {topic} haqqında nə bilirik?",
        "İcazə ver izah edim, {count} hissədən {number}-ci.",
    ),
    "ru": (
        "Наша история посвящена теме: {topic}.",
        "Сцена {number}: что мы знаем про тему {topic}?",
        "Сейчас объясню, часть {number} из {count}.",
    ),
    "tr": (
        "Hikâyemiz {topic} hakkında.",
        "Sahne {number}: {topic} hakkında ne biliyoruz?",
        "Açıklayayım, {count} bölümden {number}.",
    ),
}
# Character drafts (M16): (personality, voice reason, sample line) per language.
_CHARACTER_TEMPLATES = {
    "en": (
        "{name} is curious and kind, asks many questions, and always wants to help.",
        "A {tone} voice that suits {name}.",
        "Hi, I'm {name}! Nice to meet you.",
    ),
    "az": (
        "{name} maraqlı və mehribandır, çox sual verir və həmişə kömək etmək istəyir.",
        "{name} üçün uyğun səs: {tone}.",
        "Salam, mən {name}! Tanış olmağıma şadam.",
    ),
    "ru": (
        "{name} любопытный и добрый, задаёт много вопросов и всегда хочет помочь.",
        "Голос подходит персонажу {name}: {tone}.",
        "Привет, я {name}! Рад знакомству.",
    ),
    "tr": (
        "{name} meraklı ve naziktir, çok soru sorar ve hep yardım etmek ister.",
        "{name} için uygun bir ses: {tone}.",
        "Merhaba, ben {name}! Tanıştığıma memnun oldum.",
    ),
}
_VISUAL_TEMPLATE = (
    "A cartoon character called {name}: simple rounded shapes, bright colours, big friendly "
    "eyes, one small distinctive accessory."
)
_PLACEHOLDER_VOICE_STYLE = "friendly, clear, medium pace"
_EPISODE_IMAGE_PROMPT_TEMPLATE = (
    "Scene {number} of {count}: {names} talking about {topic}, "
    "simple illustration, soft lighting, centered composition."
)
_IMAGE_PROMPT_TEMPLATE = (
    "Scene {number} of {count}: a simple, clear illustration about {topic}, "
    "soft lighting, centered composition."
)
# M33: one recurring subject in every narration scene, so the feature works offline.
_GUIDE = RecurringSubject(
    name="Guide",
    description="A small round robot with a pale blue body, one large friendly eye, short "
    "stubby arms, and a yellow antenna.",
)


def _picture(number: int, count: int, topic: str) -> ImagePromptParts:
    """A template picture in parts (the subject part is the pre-M33 template)."""
    return ImagePromptParts(
        shot="Medium shot, 35 mm lens, eye level",
        subject=_IMAGE_PROMPT_TEMPLATE.format(number=number, count=count, topic=topic).rstrip("."),
        setting="a calm, simple room",
        light="soft daylight from a window",
        mood="calm and curious",
    )


def _invalid(scene_count: int, error: ValidationError) -> ProviderValidationError:
    return ProviderValidationError(
        f"Placeholder script is invalid for scene_count={scene_count}.",
        {"provider": "placeholder", "errors": error.errors(include_input=False)},
    )


def primary_language(language: str) -> str:
    """`az-AZ` -> `az`; unknown languages fall back to English."""
    subtag = language.split("-", 1)[0].lower()
    return subtag if subtag in _NARRATION_TEMPLATES else _DEFAULT_LANGUAGE


class PlaceholderTextProvider:
    async def write_outline(self, *, brief: OutlineBrief) -> StoryOutline:
        """A template beat sheet (English, as the real one): one line per scene."""
        topic = brief.topic.strip()
        return StoryOutline(
            hook=f"A question about {topic} that the video answers.",
            beats=[f"What {topic} is.", f"Why {topic} matters."],
            landing=f"One thing to remember about {topic}.",
            scenes=[
                f"Scene {number}: two quick beats about {topic}, ending at rest."
                for number in range(1, brief.scene_count + 1)
            ],
        )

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
        """Template narration; source material is not read (the templates stay offline).
        M34: the first cast member is shown in every scene."""
        narration_template = _NARRATION_TEMPLATES[primary_language(language)]
        values = {"topic": topic.strip(), "count": scene_count}
        shown = [cast[0].name] if cast else []
        try:
            return GeneratedScript(
                title=topic.strip(),
                recurring_subjects=[_GUIDE],
                scenes=[
                    GeneratedScene(
                        narration=narration_template.format(number=number, **values),
                        image_prompt=_picture(number, scene_count, topic.strip()).joined(),
                        subject_names=[_GUIDE.name],
                        character_names=shown,
                    )
                    for number in range(1, scene_count + 1)
                ],
            )
        except ValidationError as error:
            raise _invalid(scene_count, error) from error

    async def translate_texts(
        self, *, texts: Sequence[str], source_language: str, target_language: str
    ) -> list[str]:
        """Deterministic and visibly marked: each text after the target language code."""
        return [f"[{target_language}] {text.strip()}" for text in texts]

    async def describe_character_design(
        self, *, name: str, design: GeneratedImage
    ) -> DesignDescription:
        """Deterministic: the same description for the same name, marked as a placeholder."""
        return DesignDescription(
            visual_description=(
                f"Placeholder look of {name.strip()}: a friendly character with a round face, "
                "dark eyes, short brown hair, a teal jacket over a white shirt, and grey "
                "trousers."
            )
        )

    async def english_image_texts(self, *, texts: Sequence[str], names: Sequence[str]) -> list[str]:
        """The placeholder writes English image prompts: nothing to translate."""
        return [text.strip() for text in texts]

    async def write_publish_kit(
        self, *, title: str, topic: str, language: str, scenes: Sequence[str]
    ) -> GeneratedPublishKit:
        """A deterministic kit: the title, the scenes as the description, three chapters."""
        count = len(scenes)
        starts = sorted({1, max(1, count // 3 + 1), max(1, 2 * count // 3 + 1)})
        return GeneratedPublishKit(
            title=title.strip()[:100] or topic.strip()[:100],
            description=" ".join(scene.strip() for scene in scenes)[:4000] or topic.strip(),
            tags=[word for word in topic.split()[:8] if word],
            chapters=[
                GeneratedChapter(first_scene=start, title=f"Part {number}")
                for number, start in enumerate(starts, 1)
            ],
        )

    async def write_image_prompts(
        self,
        *,
        narrations: Sequence[str],
        topic: str,
        language: str,
        cast: Sequence[CastMember] = (),
    ) -> GeneratedImagePrompts:
        """One template picture per scene of the user's own script, each showing the
        guide (M34: and the first cast member)."""
        count = len(narrations)
        shown = [cast[0].name] if cast else []
        return GeneratedImagePrompts(
            recurring_subjects=[_GUIDE],
            scenes=[
                ScenePicture(
                    image=_picture(number, count, topic.strip()),
                    subject_names=[_GUIDE.name],
                    character_names=shown,
                )
                for number in range(1, count + 1)
            ],
        )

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
        """Every scene shows the whole cast; the first two members (or the only one) speak
        a question and an answer, and scene 1 opens with a narrator line. Without a cast the
        narrator speaks every line and the images show the topic. Shot plan (M32): scene 1
        is a wide shot; the others are medium two-shots with the dialogue on screen."""
        narrator, first, second = _DIALOGUE_TEMPLATES[primary_language(language)]
        values = {"topic": topic.strip(), "count": scene_count}
        names = [member.name for member in cast]
        asker = names[0] if names else NARRATOR_SPEAKER
        answerer = names[1] if len(names) > 1 else asker

        def lines(number: int) -> list[GeneratedLine]:
            dialogue = [
                GeneratedLine(
                    speaker=asker, text=first.format(number=number, **values), style="curious"
                ),
                GeneratedLine(
                    speaker=answerer, text=second.format(number=number, **values), style="calm"
                ),
            ]
            if number == 1:
                opening = GeneratedLine(speaker=NARRATOR_SPEAKER, text=narrator.format(**values))
                dialogue.insert(0, opening)
            return dialogue

        try:
            script = GeneratedEpisodeScript(
                title=topic.strip(),
                scenes=[
                    GeneratedEpisodeScene(
                        shot=SceneShot.wide if number == 1 else SceneShot.medium_two_shot,
                        has_dialogue_on_screen=number > 1 and bool(names),
                        image_prompt=(
                            _EPISODE_IMAGE_PROMPT_TEMPLATE.format(
                                number=number, names=" and ".join(names), **values
                            )
                            if names
                            else _IMAGE_PROMPT_TEMPLATE.format(number=number, **values)
                        ),
                        character_names=names,
                        lines=lines(number),
                    )
                    for number in range(1, scene_count + 1)
                ],
            )
        except ValidationError as error:
            raise _invalid(scene_count, error) from error
        check_episode_cast(script, names)
        return script

    async def review_script(self, *, draft: GeneratedScript, brief: ScriptBrief) -> GeneratedScript:
        """The draft unchanged (the review needs a real model)."""
        return draft

    async def review_episode_script(
        self, *, draft: GeneratedEpisodeScript, brief: ScriptBrief
    ) -> GeneratedEpisodeScript:
        """The draft unchanged (the review needs a real model)."""
        return draft

    async def review_scene_image(self, *, scene: ImageReviewScene) -> ImageReview:
        """No issues, and equal vertical strips as the characters' boxes (as
        `detect_character_regions`), so the check works offline."""
        regions = await self.detect_character_regions(
            scene=RegionScene(image=scene.image, characters=scene.characters)
        )
        return ImageReview(issues=[], regions=regions.regions)

    async def transcribe_speech(self, *, request: SpeechCheckRequest) -> SpeechTranscript:
        """The expected text, without audio tags: the check finds nothing offline."""
        return SpeechTranscript(transcript=strip_audio_tags(request.expected_text))

    async def review_clip(self, *, scene: ClipReviewScene) -> ClipReview:
        """No issues: the check works offline and finds nothing."""
        return ClipReview(issues=[])

    async def rewrite_scene(self, *, scene: SceneToRewrite, instruction: str) -> RewrittenScene:
        """Deterministic and visibly marked: the text with the instruction in brackets
        after it (each line, for an episode); the image prompt unchanged."""
        note = f" [{' '.join(instruction.split())}]"
        if scene.lines:
            return RewrittenScene(
                lines=[f"{line.text.strip()}{note}" for line in scene.lines],
                image_prompt=scene.image_prompt,
            )
        return RewrittenScene(
            narration=f"{scene.narration.strip()}{note}", image_prompt=scene.image_prompt
        )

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
        """The phrase as the name (first letter upper case; a number is added if the series
        already has it), with template personality, look, and voice style."""
        name = _unique_name(phrase, [member.name for member in existing])
        personality, _, _ = _CHARACTER_TEMPLATES[primary_language(language)]
        return CharacterDraft(
            name=name,
            personality=personality.format(name=name),
            visual_description=_VISUAL_TEMPLATE.format(name=name),
            voice_style=_PLACEHOLDER_VOICE_STYLE,
        )

    async def write_motion_prompt(self, *, scene: MotionScene) -> GeneratedMotionPrompt:
        """A template motion prompt naming the characters shown."""
        names = [member.name for member in scene.characters]
        who = " and ".join(names) if names else "the subjects"
        return GeneratedMotionPrompt(
            motion_prompt=_MOTION_TEMPLATE.format(
                who=who,
                seconds=scene.clip_seconds,
                mouths=_MOUTHS.get(scene.mouth_motion, _MOUTHS["closed"]),
            ),
            ambience_prompt=_AMBIENCE_TEMPLATE,
            end_state=_END_STATE_TEMPLATE.format(who=who) if scene.wants_end_state else "",
        )

    async def describe_character_photos(
        self,
        *,
        name: str,
        photos: Sequence[GeneratedImage],
        language: str,
        style_prompt: str,
        existing: Sequence[CastMember],
    ) -> CharacterDraft:
        """The user's name, template personality and voice style, and a look that says it
        came from photos (offline; the photos are not looked at)."""
        personality, _, _ = _CHARACTER_TEMPLATES[primary_language(language)]
        return CharacterDraft(
            name=name.strip(),
            personality=personality.format(name=name.strip()),
            visual_description=(
                f"{name.strip()} as in the {len(photos)} uploaded photo(s): the same face, "
                "build, colours, and clothes."
            ),
            voice_style=_PLACEHOLDER_VOICE_STYLE,
        )

    async def detect_character_regions(self, *, scene: RegionScene) -> DetectedRegions:
        """Equal vertical strips of the frame, one per character in the listed order (M26),
        so lip-sync with several characters works offline."""
        count = max(1, len(scene.characters))
        regions = []
        for index, member in enumerate(scene.characters):
            left = index * REGION_SCALE // count
            right = (index + 1) * REGION_SCALE // count
            regions.append(
                DetectedRegion(
                    name=member.name, is_visible=True, box_2d=[0, left, REGION_SCALE, right]
                )
            )
        return DetectedRegions(regions=regions)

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
        """Voices nobody in the series uses first, in the given order; template reasons
        and sample line."""
        ranked = sorted(voices, key=lambda voice: voice.is_used)[:count]
        if len(ranked) < count:
            raise ProviderValidationError(
                f"Only {len(ranked)} voices to suggest {count} from.", {"provider": "placeholder"}
            )
        _, reason, sample = _CHARACTER_TEMPLATES[primary_language(language)]
        return VoiceSuggestions(
            suggestions=[
                SuggestedVoice(
                    voice_name=voice.name,
                    reason=reason.format(name=character.name, tone=voice.tone),
                )
                for voice in ranked
            ],
            sample_text=sample.format(name=character.name)[:sample_max_chars],
        )


_MOTION_TEMPLATE = (
    "The scene comes to life: {who} turn, reach out, and settle into a new pose; hair and "
    "clothes sway and the light shifts. A steady push-in over {seconds} seconds. {mouths}"
)
_AMBIENCE_TEMPLATE = "A soft breeze and distant birds."
_MOUTHS = {
    "talking": "Only the one whose line it is moves their lips; everyone else keeps their "
    "mouth closed.",
    "closed": "Every mouth stays closed.",
    "lip_sync": "The speaking face stays clearly in view.",
}
_END_STATE_TEMPLATE = "{who} stand still at the end of the shot, facing the camera."


def _unique_name(phrase: str, existing: Sequence[str]) -> str:
    base = " ".join(phrase.split())
    base = (base[:1].upper() + base[1:])[:MAX_CHARACTER_NAME_LENGTH] or "Character"
    taken = {name.strip().casefold() for name in existing} | {NARRATOR_SPEAKER}
    name, number = base, 2
    while name.casefold() in taken:
        suffix = f" {number}"
        name = base[: MAX_CHARACTER_NAME_LENGTH - len(suffix)] + suffix
        number += 1
    return name
