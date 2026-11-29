"""The settings a project works with (§5): its own row for narration, its series for an
episode (with the two per-episode overrides).

Code reads language, aspect ratio, style, voices, duration, and subtitles only through
`effective_settings`, never from the project columns (they are null for episodes).
"""

from dataclasses import dataclass
from typing import cast, get_args

from app.db.enums import (
    AmbientMode,
    MouthMotion,
    QualityMode,
    SpeechPace,
    TtsProviderName,
    VideoResolution,
)
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import InvalidTransitionError
from app.providers.base import AspectRatio


@dataclass(frozen=True)
class ProjectSettings:
    language: str
    aspect_ratio: AspectRatio
    style_prompt: str
    tts_provider: TtsProviderName
    # The narrator's voice and delivery instruction.
    voice_name: str
    narration_style: str
    target_duration_seconds: int
    # Default of "Burn in subtitles" (narration projects: off).
    is_subtitles_enabled: bool
    # The clip resolution, which is also the render size.
    video_resolution: VideoResolution
    mouth_motion: MouthMotion
    # Default of every scene's ambient layer (keep or drop the clip's own sound).
    ambient_mode: AmbientMode
    # M33: automatic paid quality steps, and images drawn per generation.
    quality_mode: QualityMode = QualityMode.off
    image_candidates: int = 1
    # M36: start a scene's clip as soon as its image and speech are approved.
    auto_start_clips: bool = False
    # M36: words respelled in the text sent to TTS, `[{"word", "say"}]`.
    pronunciations: tuple[tuple[str, str], ...] = ()
    # M37: how fast the narrator speaks.
    speech_pace: SpeechPace = SpeechPace.normal

    @property
    def is_quality_mode(self) -> bool:
        return self.quality_mode is QualityMode.on


def parse_aspect_ratio(value: str) -> AspectRatio:
    if value not in get_args(AspectRatio):
        raise InvalidTransitionError(
            f"Unsupported aspect ratio '{value}'.", details={"aspect_ratio": value}
        )
    return cast(AspectRatio, value)


def effective_settings(project: Project) -> ProjectSettings:
    """The project's own settings (narration) or its series' standards (episode)."""
    series = project.series
    if series is not None:
        return series_settings(
            series,
            target_duration_seconds=project.target_duration_seconds,
            is_subtitles_enabled=project.is_subtitles_enabled,
        )
    if (
        project.language is None
        or project.aspect_ratio is None
        or project.tts_provider is None
        or project.voice_name is None
        or project.target_duration_seconds is None
        or project.video_resolution is None
        or project.mouth_motion is None
        or project.ambient_mode is None
    ):
        raise ValueError(f"Narration project {project.id} is missing its settings.")
    return ProjectSettings(
        language=project.language,
        aspect_ratio=parse_aspect_ratio(project.aspect_ratio),
        style_prompt=project.style_prompt or "",
        tts_provider=project.tts_provider,
        voice_name=project.voice_name,
        narration_style=project.narration_style or "",
        target_duration_seconds=project.target_duration_seconds,
        is_subtitles_enabled=False,
        video_resolution=project.video_resolution,
        mouth_motion=project.mouth_motion,
        ambient_mode=project.ambient_mode,
        quality_mode=project.quality_mode or QualityMode.off,
        image_candidates=project.image_candidates or 1,
        auto_start_clips=project.auto_start_clips,
        pronunciations=_pairs(project.pronunciations),
        speech_pace=project.speech_pace,
    )


def series_settings(
    series: Series,
    *,
    target_duration_seconds: int | None = None,
    is_subtitles_enabled: bool | None = None,
) -> ProjectSettings:
    """The series' standards; an episode's non-null overrides win."""
    return ProjectSettings(
        language=series.language,
        aspect_ratio=parse_aspect_ratio(series.aspect_ratio),
        style_prompt=series.style_prompt,
        tts_provider=series.tts_provider,
        voice_name=series.voice_name,
        narration_style=series.narration_style,
        target_duration_seconds=(
            target_duration_seconds
            if target_duration_seconds is not None
            else series.target_episode_duration_seconds
        ),
        is_subtitles_enabled=(
            is_subtitles_enabled
            if is_subtitles_enabled is not None
            else series.is_subtitles_enabled
        ),
        video_resolution=series.video_resolution,
        mouth_motion=series.mouth_motion,
        ambient_mode=series.ambient_mode,
        quality_mode=series.quality_mode,
        image_candidates=series.image_candidates,
        auto_start_clips=series.auto_start_clips,
        pronunciations=_pairs(series.pronunciations),
        speech_pace=series.speech_pace,
    )


def check_episode(project: Project) -> None:
    """409 unless the project is an episode (only episodes have a cast and dialogue)."""
    if not project.is_cartoon:
        raise InvalidTransitionError(
            "Only episodes of a series have a cast and dialogue lines.",
            details={"project_id": str(project.id), "format": project.format.value},
        )


def _pairs(entries: list[dict[str, str]] | None) -> tuple[tuple[str, str], ...]:
    """None before an unsaved row gets its column default."""
    return tuple((entry["word"], entry["say"]) for entry in entries or [])
