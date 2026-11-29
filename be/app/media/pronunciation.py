"""M36: the pronunciation list (pure).

Each entry `{"word", "say"}` respells a word in the text sent to TTS only: every whole-word,
case-insensitive match becomes the `say` spelling. What is stored and shown keeps the
original text: the subtitles are rebuilt from it, and ElevenLabs' word times are mapped
back to the original words (the proportional SRT when the counts differ).
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace

from app.media.subtitles import (
    TimedWord,
    build_proportional_srt,
    build_timed_srt,
    parse_srt,
    split_sentences,
)
from app.providers.base import SynthesizedAudio

MAX_PRONUNCIATIONS = 50

type Pronunciation = Mapping[str, str]


def _pattern(word: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(word.strip())}(?!\w)", re.IGNORECASE)


def _literal(say: str) -> Callable[[re.Match[str]], str]:
    return lambda _match: say


def apply_pronunciations(text: str, entries: Sequence[Pronunciation]) -> str:
    """The text with every listed word respelled (longest words first, so "Günay Ali" wins
    over "Günay")."""
    for entry in sorted(entries, key=lambda item: -len(item["word"])):
        word, say = entry["word"].strip(), entry["say"].strip()
        if word and say:
            # A function, so a backslash in `say` is never read as a group reference.
            text = _pattern(word).sub(_literal(say), text)
    return text


def contains_word(text: str, word: str) -> bool:
    return bool(word.strip()) and _pattern(word).search(text) is not None


def changed_words(before: Sequence[Pronunciation], after: Sequence[Pronunciation]) -> set[str]:
    """The words whose entry was added, removed, or respelled (lower case)."""
    old = {item["word"].strip().lower(): item["say"].strip() for item in before}
    new = {item["word"].strip().lower(): item["say"].strip() for item in after}
    return {word for word in old.keys() | new.keys() if old.get(word) != new.get(word)}


def contains_any(text: str, words: Iterable[str]) -> bool:
    return any(contains_word(text, word) for word in words)


def respellings(entries: Sequence[Pronunciation]) -> list[tuple[str, str]]:
    """`(word, say)` pairs for the speech check."""
    return [(item["word"], item["say"]) for item in entries]


def _text_words(text: str) -> list[str]:
    return [word for sentence in split_sentences(text) for word in sentence.split()]


def _duration_ms(audio: SynthesizedAudio) -> int:
    if audio.duration_ms is not None:
        return audio.duration_ms
    if audio.words:
        return audio.words[-1].end_ms
    cues = parse_srt(audio.subtitles_srt)
    return cues[-1].end_ms if cues else 0


def with_original_text(audio: SynthesizedAudio, original: str) -> SynthesizedAudio:
    """The speech of a respelled text, its subtitles and word times in the original words."""
    if audio.words:
        originals = _text_words(original)
        if len(originals) == len(audio.words):
            words = tuple(
                TimedWord(text=text, start_ms=word.start_ms, end_ms=word.end_ms)
                for text, word in zip(originals, audio.words, strict=True)
            )
            srt = build_timed_srt(original, words)
            if srt is not None:
                return replace(audio, subtitles_srt=srt, words=words)
    srt = build_proportional_srt(original, _duration_ms(audio))
    return replace(audio, subtitles_srt=srt, words=None)
