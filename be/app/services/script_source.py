"""The user's own words for a script (§8 "Stage 1", pure): their script split into scenes,
or source material (pasted text or a web page) the writer bases the script on.

A script with blank-line paragraphs uses one paragraph per scene (what the user laid out),
when that gives 3 to 20 scenes; otherwise sentences are grouped into scenes of about
`WORDS_PER_SCENE` words (about 6 seconds of speech), never splitting a sentence.
"""

import math
import re
from dataclasses import dataclass
from typing import Any

from app.media.subtitles import split_sentences

MIN_SCENES = 3
MAX_SCENES = 20
# About 6 seconds of speech at 2.5 words per second.
WORDS_PER_SCENE = 15
MAX_SOURCE_CHARS = 20_000
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class ScriptSource:
    """What a script job starts from besides the topic."""

    text: str | None = None
    url: str | None = None
    keep_wording: bool = False

    def payload(self) -> dict[str, Any]:
        return {"source_text": self.text, "source_url": self.url, "keep_wording": self.keep_wording}

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> "ScriptSource":
        payload = payload or {}
        text = payload.get("source_text")
        url = payload.get("source_url")
        return cls(
            text=str(text) if text else None,
            url=str(url) if url else None,
            keep_wording=bool(payload.get("keep_wording")),
        )


def _words(text: str) -> int:
    return len(text.split())


def split_script(text: str) -> list[str]:
    """The user's script as scene narrations, their words unchanged (whitespace tidied).
    Raises ValueError when it cannot make 3 to 20 scenes."""
    paragraphs = [" ".join(part.split()) for part in _PARAGRAPH_BREAK.split(text) if part.strip()]
    if MIN_SCENES <= len(paragraphs) <= MAX_SCENES:
        return paragraphs
    sentences = [" ".join(sentence.split()) for sentence in split_sentences(" ".join(text.split()))]
    sentences = [sentence for sentence in sentences if sentence]
    if len(sentences) < MIN_SCENES:
        raise ValueError(
            f"Your script needs at least {MIN_SCENES} sentences (or paragraphs) to make "
            f"{MIN_SCENES} scenes."
        )
    total_words = sum(_words(sentence) for sentence in sentences)
    target = max(WORDS_PER_SCENE, math.ceil(total_words / MAX_SCENES))
    scenes = _group(sentences, target)
    while len(scenes) > MAX_SCENES:
        target += 1
        scenes = _group(sentences, target)
    if len(scenes) < MIN_SCENES:
        scenes = _group(sentences, math.ceil(total_words / MIN_SCENES))
        if len(scenes) < MIN_SCENES:
            scenes = _even(sentences, MIN_SCENES)
    return scenes


def _group(sentences: list[str], target_words: int) -> list[str]:
    scenes: list[str] = []
    current: list[str] = []
    for sentence in sentences:
        current.append(sentence)
        if sum(_words(part) for part in current) >= target_words:
            scenes.append(" ".join(current))
            current = []
    if current:
        # A short tail joins the previous scene instead of standing alone.
        if scenes and sum(_words(part) for part in current) < target_words / 2:
            scenes[-1] = f"{scenes[-1]} {' '.join(current)}"
        else:
            scenes.append(" ".join(current))
    return scenes


def _even(sentences: list[str], count: int) -> list[str]:
    """`count` scenes with as equal a number of sentences as possible."""
    size, extra = divmod(len(sentences), count)
    scenes: list[str] = []
    start = 0
    for index in range(count):
        end = start + size + (1 if index < extra else 0)
        scenes.append(" ".join(sentences[start:end]))
        start = end
    return scenes
