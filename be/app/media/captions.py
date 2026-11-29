"""Word-by-word captions (pure): subtitle cues become short phrases whose words light up as
they are spoken, as an ASS subtitle file that ffmpeg's `subtitles` filter burns in.

Gemini TTS gives no word timing, so each cue's time is shared among its words in
proportion to their length (the same estimate as the sentence-proportional SRT); M28: when
real word times are known (ElevenLabs), a cue whose last words are exactly those words uses
them (an episode cue's `Name:` label lights up with its first word). A phrase holds at most
`MAX_PHRASE_WORDS` words and `MAX_PHRASE_CHARS` characters and never spans two cues; its
words switch from white to the highlight colour with ASS karaoke tags (`\\k`).
"""

from collections.abc import Sequence
from typing import Literal

from app.media.subtitles import SubtitleCue, TimedWord

CaptionStyle = Literal["plain", "highlight"]
MAX_PHRASE_WORDS = 4
MAX_PHRASE_CHARS = 26
# ASS colours are &HAABBGGRR: opaque white, and an amber highlight.
_WHITE = "&H00FFFFFF"
_HIGHLIGHT = "&H0000C8FF"
_OUTLINE = "&H00000000"
_SHADOW = "&H80000000"


def cue_words(cue: SubtitleCue, timed: Sequence[TimedWord] = ()) -> list[TimedWord]:
    """The cue's words: at their real times when `timed` holds them (the words heard inside
    the cue equal its last words), otherwise its time shared in proportion to their length."""
    words = cue.text.split()
    if not words:
        return []
    inside = [word for word in timed if cue.start_ms <= word.start_ms < cue.end_ms]
    if inside and len(inside) <= len(words):
        label = words[: len(words) - len(inside)]
        if [word.text for word in inside] == words[len(label) :]:
            first = inside[0].start_ms
            return [TimedWord(text, first, first) for text in label] + inside
    weights = [len(word) + 1 for word in words]
    total = sum(weights)
    duration = max(0, cue.end_ms - cue.start_ms)
    estimated: list[TimedWord] = []
    elapsed = 0
    for word, weight in zip(words, weights, strict=True):
        start = cue.start_ms + round(duration * elapsed / total)
        elapsed += weight
        end = cue.start_ms + round(duration * elapsed / total)
        estimated.append(TimedWord(text=word, start_ms=start, end_ms=end))
    return estimated


def phrases(cues: list[SubtitleCue], timed: Sequence[TimedWord] = ()) -> list[list[TimedWord]]:
    """Short lines to show one at a time, each within one cue."""
    result: list[list[TimedWord]] = []
    for cue in cues:
        current: list[TimedWord] = []
        for word in cue_words(cue, timed):
            length = sum(len(item.text) + 1 for item in current) + len(word.text)
            if current and (len(current) >= MAX_PHRASE_WORDS or length > MAX_PHRASE_CHARS):
                result.append(current)
                current = []
            current.append(word)
            if word.text.endswith((".", "!", "?", ",", ";", ":")):
                result.append(current)
                current = []
        if current:
            result.append(current)
    return result


def _timestamp(total_ms: int) -> str:
    centiseconds = max(0, round(total_ms / 10))
    hours, rest = divmod(centiseconds, 360_000)
    minutes, rest = divmod(rest, 6_000)
    seconds, centis = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centis:02d}"


def _escape(text: str) -> str:
    """ASS text: braces start override tags and a backslash starts an escape."""
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def build_highlight_ass(
    cues: list[SubtitleCue],
    *,
    width_px: int,
    height_px: int,
    timed: Sequence[TimedWord] = (),
) -> str:
    """An ASS file at the video size: one phrase at a time, bottom centre (raised in a
    vertical frame), each word turning amber as it is spoken (at its real time when
    `timed` has it)."""
    is_vertical = height_px > width_px
    font_size = round(min(width_px, height_px) * (0.075 if is_vertical else 0.06))
    margin_v = round(height_px * (0.22 if is_vertical else 0.08))
    outline = max(2, round(font_size / 14))
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {width_px}",
            f"PlayResY: {height_px}",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Word,Sans,{font_size},{_HIGHLIGHT},{_WHITE},{_OUTLINE},{_SHADOW},"
            f"1,0,0,0,100,100,0,0,1,{outline},1,2,60,60,{margin_v},1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
    events: list[str] = []
    for phrase in phrases(cues, timed):
        start, end = phrase[0].start_ms, phrase[-1].end_ms
        # A word stays lit until the next one starts (real times have pauses between words).
        ends = [word.start_ms for word in phrase[1:]] + [end]
        karaoke = " ".join(
            f"{{\\k{max(1, round((until - word.start_ms) / 10))}}}{_escape(word.text)}"
            for word, until in zip(phrase, ends, strict=True)
        )
        events.append(f"Dialogue: 0,{_timestamp(start)},{_timestamp(end)},Word,,0,0,0,,{karaoke}")
    return header + "\n" + "\n".join(events) + "\n"
