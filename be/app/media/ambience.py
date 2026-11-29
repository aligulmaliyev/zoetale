"""The ambient layer of a scene (CLAUDE.md §5 "Sound: ambience and music"): a clip's own
generated sound under the speech (pure functions).

The ambience plays at `level_db` and is ducked by `duck_db` more during the **speech
intervals** (the times someone speaks, from the scene's audio: the whole voiceover, or each
dialogue line), with linear ramps of `ramp_ms` before an interval starts and after it ends.
No signal-driven compressor is used, so the Animation preview (`lib/clip-preview.ts`,
`ambienceGainDb`) applies exactly the same curve: keep the two in step.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.media.dialogue import DialogueSegment

# A speech interval on the scene's timeline: (start_ms, end_ms).
type SpeechInterval = tuple[int, int]

MIN_RAMP_MS = 1


@dataclass(frozen=True)
class AmbienceMix:
    """AMBIENT_LEVEL_DB, AMBIENT_DUCK_DB, AMBIENT_DUCK_RAMP_MS."""

    level_db: float = -18.0
    duck_db: float = -10.0
    ramp_ms: int = 150


def narration_speech_intervals(audio_duration_ms: int) -> list[SpeechInterval]:
    """A narration scene speaks from its start to the end of its voiceover."""
    return [(0, audio_duration_ms)] if audio_duration_ms > 0 else []


def dialogue_speech_intervals(segments: Sequence[DialogueSegment]) -> list[SpeechInterval]:
    """An episode scene speaks during each line (not in the gaps between lines)."""
    return [
        (segment.offset_ms, segment.offset_ms + segment.duration_ms)
        for segment in segments
        if segment.duration_ms > 0
    ]


def duck_amount(time_ms: float, intervals: Sequence[SpeechInterval], ramp_ms: int) -> float:
    """How far the ambience is ducked at a time: 0 (not) to 1 (fully), with linear ramps
    from `ramp_ms` before an interval to its start, and from its end to `ramp_ms` after."""
    ramp = max(ramp_ms, MIN_RAMP_MS)
    amount = 0.0
    for start_ms, end_ms in intervals:
        rising = (time_ms - (start_ms - ramp)) / ramp
        falling = ((end_ms + ramp) - time_ms) / ramp
        amount = max(amount, min(max(min(rising, falling), 0.0), 1.0))
    return amount


def ambience_gain_db(
    time_ms: float, intervals: Sequence[SpeechInterval], mix: AmbienceMix
) -> float:
    """The ambience's gain (dB) at a time of the scene."""
    return mix.level_db + mix.duck_db * duck_amount(time_ms, intervals, mix.ramp_ms)


def _seconds(milliseconds: float) -> str:
    return f"{milliseconds / 1000:.3f}"


def ambience_volume_expression(intervals: Sequence[SpeechInterval], mix: AmbienceMix) -> str:
    """`ambience_gain_db` as an ffmpeg `volume` expression of `t` (seconds), linear gain."""
    ramp = max(mix.ramp_ms, MIN_RAMP_MS)
    terms = [
        f"clip(min((t-{_seconds(start_ms - ramp)})/{_seconds(ramp)},"
        f"({_seconds(end_ms + ramp)}-t)/{_seconds(ramp)}),0,1)"
        for start_ms, end_ms in intervals
    ]
    amount = "0"
    for term in terms:
        amount = term if amount == "0" else f"max({amount},{term})"
    return f"pow(10,({mix.level_db:g}+{mix.duck_db:g}*{amount})/20)"
