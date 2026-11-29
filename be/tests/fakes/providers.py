"""In-memory providers that satisfy the Protocols in `app/providers/base.py`.

They make no network calls, return tiny deterministic outputs, and record every call so
tests can assert on what the service layer asked for.
"""

import struct
import uuid
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from app.db.enums import SceneShot, TtsProviderName, VideoProviderName, VideoResolution
from app.errors import ProviderError
from app.media.ffmpeg import run_ffmpeg
from app.media.subtitles import format_timestamp
from app.providers.base import (
    DEFAULT_WORDS_PER_SECOND,
    NARRATOR_SPEAKER,
    AspectRatio,
    CastMember,
    CharacterBrief,
    CharacterDraft,
    ClipIssue,
    ClipReview,
    ClipReviewScene,
    ComputeUsage,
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
    GeneratedVideo,
    ImageIssue,
    ImageReview,
    ImageReviewScene,
    MotionScene,
    OutlineBrief,
    RegionScene,
    RewrittenScene,
    SceneToRewrite,
    ScriptBrief,
    SpeechCheckRequest,
    SpeechTranscript,
    StoryOutline,
    SuggestedVoice,
    SynthesizedAudio,
    TtsProvider,
    VideoCapabilities,
    VideoPollResult,
    VideoRequest,
    Voice,
    VoiceProfile,
    VoiceSuggestions,
)
from app.providers.factory import UnavailableTtsProvider
from app.providers.gemini_voices import PREBUILT_VOICES, is_gemini_voice_id
from app.services.video_pricing import VideoPricing
from app.services.voice_service import TtsProviders


def tiny_png(width_px: int = 2, height_px: int = 2) -> bytes:
    """A valid solid-grey RGB PNG, built without an image library."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width_px, height_px, 8, 2, 0, 0, 0)
    rows = b"".join(b"\x00" + b"\x80\x80\x80" * width_px for _ in range(height_px))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


@dataclass
class FakeTextProvider:
    calls: list[dict[str, object]] = field(default_factory=list)
    # M33: what the image check finds (default: one minor issue).
    image_issues: list[ImageIssue] | None = None
    # M33: what the speech check hears (default: the expected text).
    speech_transcript: str | None = None
    # M33: what the clip check finds (default: nothing).
    clip_issues: list[ClipIssue] | None = None
    # M37: the people the clip check counts per frame (default: none counted).
    people_counts: list[int] | None = None

    async def write_outline(self, *, brief: OutlineBrief) -> StoryOutline:
        self.calls.append({"format": "outline", "scene_count": brief.scene_count})
        return StoryOutline(
            hook=f"Why {brief.topic}?",
            beats=["First turn.", "Second turn."],
            landing="The takeaway.",
            scenes=[f"Outline line {number}." for number in range(1, brief.scene_count + 1)],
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
        self.calls.append(
            {
                "topic": topic,
                "language": language,
                "scene_count": scene_count,
                "target_duration_seconds": target_duration_seconds,
                "source_text": source_text,
                "has_outline": outline is not None,
                "cast": [member.name for member in cast],
            }
        )
        # M34: the first cast member is shown in every scene.
        shown = [cast[0].name] if cast else []
        return GeneratedScript(
            title=f"About {topic}",
            scenes=[
                GeneratedScene(
                    narration=f"Scene {index + 1} about {topic}.",
                    image_prompt=f"A simple illustration of {topic}, shot {index + 1}.",
                    character_names=shown,
                )
                for index in range(scene_count)
            ],
        )

    async def translate_texts(
        self, *, texts: Sequence[str], source_language: str, target_language: str
    ) -> list[str]:
        self.calls.append({"translate": list(texts), "to": target_language})
        return [f"{target_language}: {text}" for text in texts]

    async def describe_character_design(
        self, *, name: str, design: GeneratedImage
    ) -> DesignDescription:
        self.calls.append({"describe_design": name, "bytes": len(design.data)})
        return DesignDescription(visual_description=f"A look of {name} from its design.")

    async def english_image_texts(self, *, texts: Sequence[str], names: Sequence[str]) -> list[str]:
        self.calls.append({"english": list(texts), "names": list(names)})
        return [f"English: {text}" for text in texts]

    async def write_publish_kit(
        self, *, title: str, topic: str, language: str, scenes: Sequence[str]
    ) -> GeneratedPublishKit:
        self.calls.append({"publish_kit_for": list(scenes), "title": title})
        return GeneratedPublishKit(
            title=f"{title} (posted)",
            description=f"About {topic}.",
            tags=["one", "two"],
            chapters=[
                GeneratedChapter(first_scene=number, title=f"Chapter {number}")
                for number in range(1, len(scenes) + 1)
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
        self.calls.append(
            {
                "image_prompts_for": list(narrations),
                "topic": topic,
                "cast": [member.name for member in cast],
            }
        )
        prompts = GeneratedImagePrompts.model_validate(
            {"image_prompts": [f"A picture for: {text}" for text in narrations]}
        )
        for scene in prompts.scenes:
            scene.character_names = [cast[0].name] if cast else []
        return prompts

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
        """Every scene shows the whole cast; the first member speaks twice, then the second
        (or the first again) answers (same-speaker and speaker-change gaps). Scene 1 starts
        with a narrator line."""
        names = [member.name for member in cast]
        self.calls.append(
            {
                "topic": topic,
                "language": language,
                "scene_count": scene_count,
                "target_duration_seconds": target_duration_seconds,
                "format": "episode",
                "cast": names,
                "world_description": world_description,
                "tone": tone,
                "target_audience": target_audience,
                "previously": [(recap.number, recap.title) for recap in previously],
                "source_text": source_text,
            }
        )
        # Without a cast the narrator speaks every line.
        first = names[0] if names else NARRATOR_SPEAKER
        second = names[1] if len(names) > 1 else first

        def lines(number: int) -> list[GeneratedLine]:
            dialogue = [
                GeneratedLine(
                    speaker=first, text=f"Scene {number}, question one.", style="curious"
                ),
                GeneratedLine(speaker=first, text=f"Scene {number}, question two."),
                GeneratedLine(speaker=second, text=f"Scene {number}, the answer.", style="calm"),
            ]
            if number == 1:
                dialogue.insert(0, GeneratedLine(speaker=NARRATOR_SPEAKER, text=f"About {topic}."))
            return dialogue

        return GeneratedEpisodeScript(
            title=f"About {topic}",
            scenes=[
                GeneratedEpisodeScene(
                    shot=SceneShot.medium_two_shot,
                    has_dialogue_on_screen=bool(names),
                    image_prompt=f"{' and '.join(names) or 'A view'} about {topic}, shot {number}.",
                    character_names=names,
                    lines=lines(number),
                )
                for number in range(1, scene_count + 1)
            ],
        )

    async def rewrite_scene(self, *, scene: SceneToRewrite, instruction: str) -> RewrittenScene:
        """Upper-cases the text (each line for an episode); records the call."""
        self.calls.append(
            {
                "format": "rewrite_scene",
                "instruction": instruction,
                "narration": scene.narration,
                "lines": [(line.speaker, line.text) for line in scene.lines],
                "previous_text": scene.previous_text,
                "next_text": scene.next_text,
            }
        )
        if scene.lines:
            return RewrittenScene(
                lines=[line.text.upper() for line in scene.lines], image_prompt=scene.image_prompt
            )
        return RewrittenScene(narration=scene.narration.upper(), image_prompt=scene.image_prompt)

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
        """The phrase, capitalised, as the name; a fixed look and voice style."""
        self.calls.append(
            {
                "format": "draft_character",
                "phrase": phrase,
                "language": language,
                "world_description": world_description,
                "tone": tone,
                "target_audience": target_audience,
                "style_prompt": style_prompt,
                "existing": [member.name for member in existing],
            }
        )
        name = phrase[:1].upper() + phrase[1:]
        return CharacterDraft(
            name=name,
            personality=f"{name} is brave.",
            visual_description=f"A small cartoon {phrase}.",
            voice_style="bright",
        )

    async def write_motion_prompt(self, *, scene: MotionScene) -> GeneratedMotionPrompt:
        self.calls.append(
            {
                "format": "motion_prompt",
                "scene_number": scene.scene_number,
                "speech": scene.speech,
                "characters": [member.name for member in scene.characters],
                "clip_seconds": scene.clip_seconds,
                "mouth_motion": scene.mouth_motion,
                "image_mime_type": scene.image.mime_type,
            }
        )
        return GeneratedMotionPrompt(
            motion_prompt=f"Scene {scene.scene_number} moves; mouths {scene.mouth_motion}.",
            ambience_prompt=f"Scene {scene.scene_number} sounds.",
            end_state=f"Scene {scene.scene_number} ends." if scene.wants_end_state else "",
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
        self.calls.append(
            {
                "format": "character_from_photos",
                "name": name,
                "photo_mime_types": [photo.mime_type for photo in photos],
            }
        )
        return CharacterDraft(
            name=name,
            personality=f"{name} is calm.",
            visual_description=f"{name} as in the photos.",
            voice_style="calm",
        )

    async def review_script(self, *, draft: GeneratedScript, brief: ScriptBrief) -> GeneratedScript:
        """Upper-cases the first scene's narration (a visible change); records the call."""
        self.calls.append({"format": "script_review", "words_per_second": brief.words_per_second})
        first = draft.scenes[0].model_copy(update={"narration": draft.scenes[0].narration.upper()})
        return draft.model_copy(update={"scenes": [first, *draft.scenes[1:]]})

    async def review_episode_script(
        self, *, draft: GeneratedEpisodeScript, brief: ScriptBrief
    ) -> GeneratedEpisodeScript:
        self.calls.append({"format": "episode_script_review"})
        return draft

    async def transcribe_speech(self, *, request: SpeechCheckRequest) -> SpeechTranscript:
        self.calls.append({"format": "speech_check", "language": request.language})
        heard = request.expected_text if self.speech_transcript is None else self.speech_transcript
        return SpeechTranscript(transcript=heard)

    async def review_clip(self, *, scene: ClipReviewScene) -> ClipReview:
        self.calls.append({"format": "clip_review", "frames": len(scene.frames)})
        return ClipReview(
            issues=list(self.clip_issues or []),
            people_counts=list(self.people_counts or [])[: len(scene.frames)],
        )

    async def review_scene_image(self, *, scene: ImageReviewScene) -> ImageReview:
        """One `other` issue (so the warning path is seen) and the region boxes."""
        self.calls.append(
            {
                "format": "image_review",
                "characters": [member.name for member in scene.characters],
                "speakers": list(scene.speakers),
            }
        )
        regions = await self.detect_character_regions(
            scene=RegionScene(image=scene.image, characters=scene.characters)
        )
        self.calls.pop()
        return ImageReview(
            issues=(
                list(self.image_issues)
                if self.image_issues is not None
                else [ImageIssue(code="other", detail="Checked by the fake.", severity="minor")]
            ),
            regions=regions.regions,
        )

    async def detect_character_regions(self, *, scene: RegionScene) -> DetectedRegions:
        self.calls.append(
            {
                "format": "character_regions",
                "characters": [member.name for member in scene.characters],
                "image_mime_type": scene.image.mime_type,
            }
        )
        count = max(1, len(scene.characters))
        return DetectedRegions(
            regions=[
                DetectedRegion(
                    name=member.name,
                    is_visible=True,
                    box_2d=[100, index * 1000 // count, 900, (index + 1) * 1000 // count],
                )
                for index, member in enumerate(scene.characters)
            ]
        )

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
        """The first `count` unused voices (then used ones), in the given order."""
        self.calls.append(
            {
                "format": "suggest_voices",
                "character": character.name,
                "voice_style": character.voice_style,
                "language": language,
                "used": [voice.name for voice in voices if voice.is_used],
                "count": count,
                "sample_max_chars": sample_max_chars,
            }
        )
        ranked = sorted(voices, key=lambda voice: voice.is_used)[:count]
        return VoiceSuggestions(
            suggestions=[
                SuggestedVoice(voice_name=voice.name, reason=f"Fits {character.name}.")
                for voice in ranked
            ],
            sample_text=f"I am {character.name}."[:sample_max_chars],
        )


@dataclass
class FakeImageProvider:
    calls: list[dict[str, object]] = field(default_factory=list)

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
        self.calls.append(
            {
                "prompt": prompt,
                "aspect_ratio": aspect_ratio,
                "has_reference": reference_image is not None,
                "scene_number": scene_number,
                "character_reference_count": len(character_references),
                "style_reference_count": len(style_references),
            }
        )
        return GeneratedImage(data=tiny_png(), mime_type="image/png")


def gemini_voice(name: str, description: str) -> Voice:
    """A Gemini-style voice: multilingual, no gender, described in one word."""
    return Voice(name, "multilingual", None, f"{name} ({description})", description)


@dataclass
class FakeTtsProvider:
    """Speaks Gemini voice IDs: its own voices (two by default, so tests can run out of
    unused voices) and `voice_...` / `voicekey_...` IDs (Voice Design), like the real one."""

    voices: list[Voice] = field(
        default_factory=lambda: [gemini_voice("Kore", "Firm"), gemini_voice("Puck", "Upbeat")]
    )
    calls: list[dict[str, object]] = field(default_factory=list)

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        self.calls.append({"text": text, "voice": voice, "style": style})
        subtitles = f"1\n00:00:00,000 --> 00:00:01,000\n{text}\n"
        # Placeholder bytes, not decodable audio; a real clip is produced where ffmpeg is needed.
        return SynthesizedAudio(audio_mp3=b"ID3fake-audio", subtitles_srt=subtitles)

    async def list_voices(self, *, language: str | None = None) -> list[Voice]:
        # Gemini voices are multilingual: the language filters nothing.
        return list(self.voices)

    def is_valid_voice(self, voice: str) -> bool:
        known = any(known.short_name == voice for known in self.voices)
        return known or (is_gemini_voice_id(voice) and voice not in PREBUILT_VOICES)


@dataclass
class ToneTtsProvider(FakeTtsProvider):
    """Like FakeTtsProvider, but returns a real, decodable MP3 tone made with ffmpeg.

    Each call is 100 ms longer than the one before, so scenes differ in length.
    """

    base_duration_ms: int = 800

    async def synthesize(
        self, *, text: str, voice: str, style: str | None = None
    ) -> SynthesizedAudio:
        duration_ms = self.base_duration_ms + 100 * len(self.calls)
        await super().synthesize(text=text, voice=voice, style=style)
        audio = await run_ffmpeg(
            [
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={duration_ms / 1000:.3f}",
                "-c:a",
                "libmp3lame",
                "-f",
                "mp3",
                "-",
            ],
            timeout_seconds=30,
        )
        subtitles = f"1\n00:00:00,000 --> {format_timestamp(duration_ms)}\n{text}\n"
        return SynthesizedAudio(audio_mp3=audio, subtitles_srt=subtitles)


GEMINI_UNAVAILABLE_REASON = "GEMINI_API_KEY is not set."


def fake_tts_providers(
    gemini: TtsProvider | None = None, *, unavailable_reason: str | None = None
) -> TtsProviders:
    """Gemini TTS backed by `gemini` (default: a FakeTtsProvider); with
    `unavailable_reason` it is unavailable and cannot even list voices (a configuration
    problem)."""
    provider: TtsProvider = gemini or FakeTtsProvider()
    reasons: dict[TtsProviderName, str] = {}
    if unavailable_reason is not None:
        provider = UnavailableTtsProvider(
            TtsProviderName.gemini, unavailable_reason, can_list_voices=False
        )
        reasons[TtsProviderName.gemini] = unavailable_reason
    return TtsProviders(
        {TtsProviderName.gemini: provider},
        default=TtsProviderName.gemini,
        unavailable_reasons=reasons,
    )


@dataclass
class FakeVoiceDesigner:
    """Voice Design without Google: IDs `voice_fake1`, `voice_fake2`, ...; records calls.
    `create_error` fails every create; `delete_errors` fails the deletion of given IDs."""

    prompts: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    create_error: ProviderError | None = None
    delete_errors: dict[str, ProviderError] = field(default_factory=dict)
    # The voices this key's project has (M22); None: every voice it is asked about.
    known_voices: set[str] | None = None
    looked_up: list[str] = field(default_factory=list)

    async def create_voice(self, *, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.create_error is not None:
            raise self.create_error
        voice_id = f"voice_fake{len(self.created) + 1}"
        self.created.append(voice_id)
        return voice_id

    async def delete_voice(self, voice_id: str) -> None:
        error = self.delete_errors.get(voice_id)
        if error is not None:
            raise error
        self.deleted.append(voice_id)

    async def has_voice(self, voice_id: str) -> bool:
        self.looked_up.append(voice_id)
        return self.known_voices is None or voice_id in self.known_voices


# --- Video -----------------------------------------------------------------------------------


async def tiny_mp4(duration_seconds: float = 1.0) -> bytes:
    """A real, decodable silent MP4 (64x36, 24 fps) made with ffmpeg."""
    return await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=64x36:rate=24:duration={duration_seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "frag_keyframe+empty_moov",
            "-f",
            "mp4",
            "pipe:1",
        ],
        timeout_seconds=30,
    )


# The fake video engine's price: 10 GPU seconds per second of clip at $0.005 per GPU second,
# so a second of clip costs $0.05 (round numbers in the tests).
FAKE_GPU_SECONDS_PER_OUTPUT_SECOND = 10.0
FAKE_VIDEO_PRICING = VideoPricing(
    gpu_price_usd_per_second=Decimal("0.005"),
    gpu_seconds_per_output_second={VideoProviderName.runpod_wan.value: 10.0},
)


@dataclass
class FakeVideoProvider:
    """A video provider without RunPod: records every paid `start`, answers polls from
    `poll_results` (then `done`, with the GPU time of `FAKE_GPU_SECONDS_PER_OUTPUT_SECOND`
    per second of the segment), and downloads `video`. Named like Wan and billed by GPU time,
    priced by `FAKE_VIDEO_PRICING` at $0.05 per second of clip. Fixed segment lengths (4, 6,
    8 s; 8 s at 1080p), so the multi-segment paths are exercised; `exact_length=True` plans
    like Wan."""

    video: bytes
    poll_results: list[VideoPollResult] = field(default_factory=list)
    start_error: BaseException | None = None
    download_error: ProviderError | None = None
    provider_name: VideoProviderName = VideoProviderName.runpod_wan
    exact_length: bool = False
    starts: list[VideoRequest] = field(default_factory=list)
    polls: list[str] = field(default_factory=list)
    downloads: list[str] = field(default_factory=list)
    cancels: list[str] = field(default_factory=list)
    cancel_usage: ComputeUsage | None = None
    _seconds: dict[str, float] = field(default_factory=dict)

    @property
    def name(self) -> VideoProviderName:
        return self.provider_name

    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities:
        if self.exact_length:
            return VideoCapabilities(
                model="wan-test", segment_seconds=(8,), fps=16, exact_length=True, max_seconds=8
            )
        segments = (8,) if resolution is VideoResolution.p1080 else (4, 6, 8)
        return VideoCapabilities(model="wan-test", segment_seconds=segments, fps=24)

    async def start(self, request: VideoRequest) -> str:
        self.starts.append(request)
        if self.start_error is not None:
            raise self.start_error
        name = f"runpod:fake:{uuid.uuid4()}"
        self._seconds[name] = (
            request.exact_duration_ms / 1000
            if request.exact_duration_ms is not None
            else request.duration_seconds
        )
        return name

    async def poll(self, operation_name: str) -> VideoPollResult:
        self.polls.append(operation_name)
        result = self.poll_results.pop(0) if self.poll_results else VideoPollResult("done")
        if result.state != "done" or result.usage is not None:
            return result
        # A finished segment used the GPU time of its length (billed like Wan).
        seconds = self._seconds.get(operation_name, 0.0)
        usage = ComputeUsage(
            delay_ms=0, execution_ms=round(seconds * 1000 * FAKE_GPU_SECONDS_PER_OUTPUT_SECOND)
        )
        return VideoPollResult("done", usage=usage)

    async def download(self, operation_name: str) -> GeneratedVideo:
        self.downloads.append(operation_name)
        if self.download_error is not None:
            raise self.download_error
        return GeneratedVideo(data=self.video, mime_type="video/mp4")

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        self.cancels.append(operation_name)
        return self.cancel_usage
