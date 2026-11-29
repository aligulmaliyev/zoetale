"""How fast a project's voices really speak (M32, `plans/milestones/M32/M32-decisions.md`).

The script writer is told how many words fit a scene. Until M32 that came from a fixed
2.5 words per second; voices differ, so scenes ran long, needed a second clip segment, or
were slowed down. The pace is now measured from the owner's own approved audio: words in
the text it was made from, over the file's duration (what a clip must cover).

- Narration: the project's narrator voice in its language.
- Episode: the voices of its cast and its narrator, in the series language.

Approved current audio always matches its voice's current settings (a voice change sends
it back to draft). Audio of narration projects and of episode lines is counted alike, by
voice ID (the ID's shape tells the provider). Only the project owner's rows are read: the
script job runs outside a request, so this query filters by owner itself.
"""

import re
from dataclasses import dataclass

from sqlalchemy import select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectFormat
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.providers.base import DEFAULT_WORDS_PER_SECOND
from app.services.project_settings import effective_settings

# The latest clips the pace is measured over.
MAX_SAMPLES = 40
# Fewer clips or less speech than this: the default pace.
MIN_SAMPLES = 8
MIN_SPEECH_MS = 30_000
# A measured pace outside this range is clamped (a broken file must not skew a script).
MIN_WORDS_PER_SECOND = 1.5
MAX_WORDS_PER_SECOND = 4.0

_AUDIO_TAG = re.compile(r"\[[^\]]*\]")


@dataclass(frozen=True)
class SpeechRate:
    words_per_second: float
    # The clips it was measured from; 0 when it is the default.
    samples: int

    @property
    def is_measured(self) -> bool:
        return self.samples > 0


DEFAULT_RATE = SpeechRate(words_per_second=DEFAULT_WORDS_PER_SECOND, samples=0)


def count_words(text: str) -> int:
    """Spoken words of a text: audio tags (`[whispers]`, M28) are not spoken."""
    return len(_AUDIO_TAG.sub(" ", text).split())


def measure(samples: list[tuple[str, int]]) -> SpeechRate:
    """The pace of (text, duration in ms) samples, or the default with too little (pure)."""
    words = sum(count_words(text) for text, _ in samples)
    milliseconds = sum(duration_ms for _, duration_ms in samples)
    if len(samples) < MIN_SAMPLES or milliseconds < MIN_SPEECH_MS or words == 0:
        return DEFAULT_RATE
    rate = words * 1000 / milliseconds
    return SpeechRate(
        words_per_second=round(min(MAX_WORDS_PER_SECOND, max(MIN_WORDS_PER_SECOND, rate)), 2),
        samples=len(samples),
    )


def project_voices(project: Project) -> set[str]:
    """The voices that will speak the project's script: its narrator's, and (episode) its
    cast's."""
    voices = {effective_settings(project).voice_name}
    if project.is_cartoon:
        voices |= {character.voice_name for character in project.cast}
    return voices


async def speech_rate(session: AsyncSession, project: Project) -> SpeechRate:
    """The measured pace of the project's voices in its language (see the module)."""
    language = effective_settings(project).language
    voices = project_voices(project)
    narration = (
        select(
            AudioAsset.prompt_snapshot.label("text"),
            AudioAsset.duration_ms.label("duration_ms"),
            AudioAsset.updated_at.label("updated_at"),
        )
        .join(Scene, Scene.id == AudioAsset.scene_id)
        .join(Project, Project.id == Scene.project_id)
        .where(
            Project.owner_id == project.owner_id,
            Project.format == ProjectFormat.narration,
            Project.language == language,
            Project.voice_name.in_(voices),
            AudioAsset.is_current.is_(True),
            AudioAsset.status == ContentStatus.approved,
            AudioAsset.duration_ms.is_not(None),
            AudioAsset.prompt_snapshot.is_not(None),
        )
    )
    lines = (
        select(
            LineAudioAsset.prompt_snapshot.label("text"),
            LineAudioAsset.duration_ms.label("duration_ms"),
            LineAudioAsset.updated_at.label("updated_at"),
        )
        .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
        .join(Scene, Scene.id == DialogueLine.scene_id)
        .join(Project, Project.id == Scene.project_id)
        .join(Series, Series.id == Project.series_id)
        .where(
            Project.owner_id == project.owner_id,
            Series.language == language,
            LineAudioAsset.voice_snapshot.in_(voices),
            LineAudioAsset.is_current.is_(True),
            LineAudioAsset.status == ContentStatus.approved,
            LineAudioAsset.duration_ms.is_not(None),
            LineAudioAsset.prompt_snapshot.is_not(None),
        )
    )
    every = union_all(narration, lines).subquery()
    rows = await session.execute(
        select(every.c.text, every.c.duration_ms)
        .order_by(every.c.updated_at.desc())
        .limit(MAX_SAMPLES)
    )
    return measure([(str(text), int(duration_ms)) for text, duration_ms in rows])
