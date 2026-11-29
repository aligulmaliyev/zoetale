"""Which video segments a scene needs (CLAUDE.md §8 "Clip planning"). Pure functions.

A scene lasts `needed_ms` (its audio plus the render's padding). A clip is one or more
segments of lengths the provider allows. The plan uses the fewest segments that cover the
scene, allowing the render to slow the clip down by at most `max_slowdown`; the last
segment is the shortest allowed length that covers the rest. Slowing down is used only
to avoid an extra segment, never to pick a shorter one.

M25: an `exact_length` provider (RunPod) makes any length in whole frames, so its clip is
the scene itself: the fewest equal segments of at most `max_seconds`, each rounded up to
whole frames; nothing is trimmed or slowed down.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from app.errors import InvalidTransitionError
from app.media.ffmpeg import CLIP_PADDING_MS


@dataclass(frozen=True)
class ClipPlan:
    """The segment lengths (seconds), and how the render fits them to the scene."""

    segment_seconds: tuple[int, ...]
    needed_ms: int
    # M25, exact-length providers: every segment lasts exactly this long (whole frames);
    # `segment_seconds` is then that length rounded up to whole seconds.
    exact_segment_ms: int | None = None

    @property
    def total_ms(self) -> int:
        if self.exact_segment_ms is not None:
            return self.exact_segment_ms * len(self.segment_seconds)
        return sum(self.segment_seconds) * 1000

    @property
    def output_ms(self) -> int:
        """The length of video the provider generates (and bills)."""
        return self.total_ms

    @property
    def slowdown(self) -> float:
        """How much the render slows the clip down (1.0: none; it trims the excess)."""
        return max(1.0, self.needed_ms / self.total_ms)

    @property
    def paid_seconds(self) -> int:
        return sum(self.segment_seconds)


def scene_needed_ms(audio_duration_ms: int) -> int:
    """The length of a scene: its audio plus the padding the render adds."""
    return audio_duration_ms + CLIP_PADDING_MS


def plan_clip(
    needed_ms: int,
    allowed_seconds: Sequence[int],
    *,
    max_slowdown: float,
    max_segments: int,
) -> ClipPlan:
    """The segments for a scene of `needed_ms`. 409 (`scene_too_long`) when it needs more
    than `max_segments` segments."""
    if not allowed_seconds:
        raise ValueError("The provider allows no segment length.")
    if needed_ms <= 0:
        raise ValueError("A scene has a positive length.")
    longest = max(allowed_seconds)
    longest_ms = longest * 1000
    count = max(1, math.ceil(needed_ms / (longest_ms * max_slowdown)))
    if count > max_segments:
        raise InvalidTransitionError(
            f"The scene is too long for {max_segments} video segments of {longest} s; split it.",
            details={
                "reason": "scene_too_long",
                "needed_ms": needed_ms,
                "max_ms": round(max_segments * longest_ms * max_slowdown),
            },
        )
    full = (longest,) * (count - 1)
    rest_ms = needed_ms - (count - 1) * longest_ms
    if rest_ms <= longest_ms:
        last = min(seconds for seconds in allowed_seconds if seconds * 1000 >= rest_ms)
        return ClipPlan(segment_seconds=(*full, last), needed_ms=needed_ms)
    return ClipPlan(segment_seconds=(*full, longest), needed_ms=needed_ms)


def exact_segment_ms(needed_ms: int, segments: int, fps: int) -> int:
    """One segment of an exact-length clip: an equal share of the scene, rounded up to
    whole frames at `fps`."""
    share = math.ceil(needed_ms / segments)
    frames = math.ceil(share * fps / 1000)
    return math.ceil(frames * 1000 / fps)


def plan_exact_clip(needed_ms: int, *, max_seconds: int, fps: int, max_segments: int) -> ClipPlan:
    """An exact-length clip (M25): the fewest equal segments of at most `max_seconds` that
    make the scene exactly; 409 (`scene_too_long`) beyond `max_segments`."""
    if needed_ms <= 0:
        raise ValueError("A scene has a positive length.")
    count = max(1, math.ceil(needed_ms / (max_seconds * 1000)))
    if count > max_segments:
        raise InvalidTransitionError(
            f"The scene is too long for {max_segments} video segments of {max_seconds} s; "
            "split it.",
            details={
                "reason": "scene_too_long",
                "needed_ms": needed_ms,
                "max_ms": max_segments * max_seconds * 1000,
            },
        )
    segment_ms = exact_segment_ms(needed_ms, count, fps)
    return ClipPlan(
        segment_seconds=(math.ceil(segment_ms / 1000),) * count,
        needed_ms=needed_ms,
        exact_segment_ms=segment_ms,
    )


def covers_duration(segment_seconds: Sequence[int], needed_ms: int, *, max_slowdown: float) -> bool:
    """Whether a clip planned as `segment_seconds` still fits a scene of `needed_ms`
    (trimmed, or slowed down by at most `max_slowdown`)."""
    return needed_ms <= sum(segment_seconds) * 1000 * max_slowdown
