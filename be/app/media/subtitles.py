"""Build, parse, and merge SRT subtitles, and word timings (pure functions)."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

_TIMESTAMP = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")
_CUE_TIMING = re.compile(rf"^\s*{_TIMESTAMP.pattern}\s*-->\s*{_TIMESTAMP.pattern}")
# A sentence ends at . ! ? … (or their CJK forms), plus any closing quotes or brackets,
# followed by whitespace or the end of the text.
_SENTENCE_END = re.compile(
    r"(?<=[.!?\u2026\u3002\uff01\uff1f])[\"'\u201d\u2019\u00bb)\]]*(?:\s+|$)"
)


@dataclass(frozen=True)
class SubtitleCue:
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class TimedWord:
    """A spoken word and when it is heard (M28: real times from ElevenLabs; captions
    estimate them otherwise)."""

    text: str
    start_ms: int
    end_ms: int


# An ElevenLabs audio tag sent before the text, e.g. `[whispers]`: never a spoken word.
_AUDIO_TAG = re.compile(r"^\[[^\[\]]*\]$")


def _to_ms(hours: str, minutes: str, seconds: str, millis: str) -> int:
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)


def format_timestamp(total_ms: int) -> str:
    """5300 -> `00:00:05,300`."""
    hours, remainder = divmod(max(0, total_ms), 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt(srt: str) -> list[SubtitleCue]:
    """Cues from SRT text; blocks without a timing line are skipped."""
    cues: list[SubtitleCue] = []
    for block in re.split(r"\n\s*\n", srt.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        for index, line in enumerate(lines):
            match = _CUE_TIMING.match(line)
            if match is None:
                continue
            groups = match.groups()
            text = "\n".join(lines[index + 1 :]).strip()
            if text:
                cues.append(SubtitleCue(_to_ms(*groups[:4]), _to_ms(*groups[4:]), text))
            break
    return cues


def merge_srt(parts: list[tuple[str, int]]) -> str:
    """Join `(srt_text, offset_ms)` parts into one SRT, shifting and renumbering cues."""
    blocks: list[str] = []
    for srt, offset_ms in parts:
        for cue in parse_srt(srt):
            start = format_timestamp(cue.start_ms + offset_ms)
            end = format_timestamp(cue.end_ms + offset_ms)
            blocks.append(f"{len(blocks) + 1}\n{start} --> {end}\n{cue.text}\n")
    return "\n".join(blocks)


def label_srt(srt: str, speaker_name: str | None) -> str:
    """Prefix every cue with `Name: ` (dialogue subtitles); `None` (narrator) keeps the text."""
    if speaker_name is None:
        return srt
    blocks = [
        f"{index}\n{format_timestamp(cue.start_ms)} --> {format_timestamp(cue.end_ms)}\n"
        f"{speaker_name}: {cue.text}\n"
        for index, cue in enumerate(parse_srt(srt), start=1)
    ]
    return "\n".join(blocks)


def split_sentences(text: str) -> list[str]:
    """Sentences of `text`, whitespace-normalized; text without end punctuation is one sentence.

    A piece starting with a lowercase letter continues the previous sentence
    (`"Ready?" she asked.`, `Wait... then go.`).
    """
    pieces: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        pieces.append(text[start : match.end()])
        start = match.end()
    pieces.append(text[start:])
    sentences: list[str] = []
    for piece in (" ".join(piece.split()) for piece in pieces):
        if not piece:
            continue
        if sentences and piece[0].islower():
            sentences[-1] = f"{sentences[-1]} {piece}"
        else:
            sentences.append(piece)
    return sentences


def build_proportional_srt(text: str, duration_ms: int) -> str:
    """One cue per sentence, sharing `duration_ms` in proportion to each sentence's length.

    For speech without timing data (e.g. Gemini TTS). Length counts non-space characters;
    boundaries are rounded from the running total, so cues touch and the last one ends
    exactly at `duration_ms`.
    """
    sentences = split_sentences(text)
    if not sentences or duration_ms <= 0:
        return ""
    weights = [len("".join(sentence.split())) for sentence in sentences]
    total_weight = sum(weights)
    blocks: list[str] = []
    cumulative_weight = 0
    start_ms = 0
    for index, (sentence, weight) in enumerate(zip(sentences, weights, strict=True)):
        cumulative_weight += weight
        end_ms = round(duration_ms * cumulative_weight / total_weight)
        timing = f"{format_timestamp(start_ms)} --> {format_timestamp(end_ms)}"
        blocks.append(f"{index + 1}\n{timing}\n{sentence}\n")
        start_ms = end_ms
    return "\n".join(blocks)


def words_from_alignment(
    characters: Sequence[str], starts_seconds: Sequence[float], ends_seconds: Sequence[float]
) -> list[TimedWord]:
    """Words from a character alignment (ElevenLabs `alignment`): characters joined at
    whitespace, each word from its first character's start to its last one's end. Audio
    tags (`[whispers]`) are dropped. Empty when the three lists do not line up."""
    if not (len(characters) == len(starts_seconds) == len(ends_seconds)):
        return []
    words: list[TimedWord] = []
    current: list[str] = []
    start_ms = end_ms = 0
    for character, start, end in zip(characters, starts_seconds, ends_seconds, strict=True):
        if character.isspace() or not character:
            if current:
                words.append(TimedWord("".join(current), start_ms, end_ms))
                current = []
            continue
        if not current:
            start_ms = round(start * 1000)
        current.append(character)
        end_ms = max(start_ms, round(end * 1000))
    if current:
        words.append(TimedWord("".join(current), start_ms, end_ms))
    return [word for word in words if not _AUDIO_TAG.match(word.text)]


def build_timed_srt(text: str, words: Sequence[TimedWord]) -> str | None:
    """One cue per sentence at the real times of its words: from its first word's start to
    the next sentence's start (the last to its last word's end). None when the words are
    not exactly the text's words (the caller falls back to the proportional SRT)."""
    sentences = split_sentences(text)
    sentence_words = [sentence.split() for sentence in sentences]
    if not sentences or [word.text for word in words] != [
        word for group in sentence_words for word in group
    ]:
        return None
    starts: list[int] = []
    ends: list[int] = []
    index = 0
    for group in sentence_words:
        starts.append(words[index].start_ms)
        index += len(group)
        ends.append(words[index - 1].end_ms)
    blocks: list[str] = []
    for number, sentence in enumerate(sentences):
        start_ms = starts[number]
        end_ms = starts[number + 1] if number + 1 < len(sentences) else ends[number]
        end_ms = max(end_ms, start_ms + 1)
        timing = f"{format_timestamp(start_ms)} --> {format_timestamp(end_ms)}"
        blocks.append(f"{number + 1}\n{timing}\n{sentence}\n")
    return "\n".join(blocks)


def words_to_json(words: Sequence[TimedWord]) -> str:
    return json.dumps(
        [{"word": word.text, "start_ms": word.start_ms, "end_ms": word.end_ms} for word in words],
        ensure_ascii=False,
    )


def words_from_json(raw: str) -> list[TimedWord]:
    """Stored word timings; an unreadable file gives none (captions then estimate)."""
    try:
        items = json.loads(raw)
        return [
            TimedWord(str(item["word"]), int(item["start_ms"]), int(item["end_ms"]))
            for item in items
        ]
    except (ValueError, TypeError, KeyError):
        return []


def shift_words(words: Sequence[TimedWord], offset_ms: int) -> list[TimedWord]:
    return [
        TimedWord(word.text, word.start_ms + offset_ms, word.end_ms + offset_ms) for word in words
    ]
