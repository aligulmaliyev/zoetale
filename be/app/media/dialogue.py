"""Timing of a cartoon scene's dialogue (pure functions).

A scene's audio is its line audio played in order, with a short silence after every line
but the last: `same_speaker_gap_ms` when the next line has the same speaker, and
`speaker_change_gap_ms` when it changes (the narrator counts as a speaker).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class DialogueSegment:
    """One line inside the assembled scene audio: it starts at `offset_ms`, speaks for
    `duration_ms`, and is followed by `gap_ms` of silence."""

    offset_ms: int
    duration_ms: int
    gap_ms: int

    @property
    def length_ms(self) -> int:
        return self.duration_ms + self.gap_ms


def dialogue_segments(
    speaker_ids: Sequence[uuid.UUID | None],
    durations_ms: Sequence[int],
    *,
    same_speaker_gap_ms: int,
    speaker_change_gap_ms: int,
) -> list[DialogueSegment]:
    """Where each line sits in the scene audio; `None` speaker is the narrator."""
    if len(speaker_ids) != len(durations_ms):
        raise ValueError("Every line needs a speaker and a duration.")
    segments: list[DialogueSegment] = []
    offset_ms = 0
    for index, duration_ms in enumerate(durations_ms):
        if index == len(durations_ms) - 1:
            gap_ms = 0
        elif speaker_ids[index] == speaker_ids[index + 1]:
            gap_ms = same_speaker_gap_ms
        else:
            gap_ms = speaker_change_gap_ms
        segment = DialogueSegment(offset_ms=offset_ms, duration_ms=duration_ms, gap_ms=gap_ms)
        segments.append(segment)
        offset_ms += segment.length_ms
    return segments


def dialogue_duration_ms(segments: Sequence[DialogueSegment]) -> int:
    return sum(segment.length_ms for segment in segments)
