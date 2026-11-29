"""Clip planning (CLAUDE.md §8): the shortest supported clip that covers a scene, slowing
down by at most 15 %, at most 3 segments."""

import pytest

from app.errors import InvalidTransitionError
from app.media.ffmpeg import CLIP_PADDING_MS
from app.services.clip_planning import covers_duration, plan_clip, scene_needed_ms

LITE_720P = (4, 6, 8)
P1080 = (8,)


def _plan(needed_ms: int, allowed: tuple[int, ...] = LITE_720P) -> tuple[int, ...]:
    return plan_clip(needed_ms, allowed, max_slowdown=1.15, max_segments=3).segment_seconds


@pytest.mark.parametrize(
    ("needed_ms", "segments"),
    [
        (1000, (4,)),
        (3000, (4,)),
        (4000, (4,)),
        (4001, (6,)),
        (5000, (6,)),
        (7500, (8,)),
        (8000, (8,)),
        # Up to 8 s x 1.15 one segment is slowed down rather than paying for a second.
        (9000, (8,)),
        (9200, (8,)),
        (9201, (8, 4)),
        (13000, (8, 6)),
        (17000, (8, 8)),
        (18400, (8, 8)),
        (18401, (8, 8, 4)),
        (27600, (8, 8, 8)),
    ],
)
def test_the_fewest_segments_and_the_shortest_last_one(
    needed_ms: int, segments: tuple[int, ...]
) -> None:
    assert _plan(needed_ms) == segments


def test_slowdown_is_used_only_when_every_segment_is_full() -> None:
    slowed = plan_clip(9000, LITE_720P, max_slowdown=1.15, max_segments=3)
    trimmed = plan_clip(5000, LITE_720P, max_slowdown=1.15, max_segments=3)

    assert slowed.slowdown == pytest.approx(9000 / 8000)
    assert trimmed.slowdown == 1.0
    assert (slowed.paid_seconds, slowed.total_ms) == (8, 8000)


def test_1080p_has_only_eight_second_segments() -> None:
    assert _plan(3000, P1080) == (8,)
    assert _plan(13000, P1080) == (8, 8)


def test_a_scene_longer_than_three_segments_is_409() -> None:
    with pytest.raises(InvalidTransitionError) as refused:
        _plan(27601)

    assert refused.value.details == {
        "reason": "scene_too_long",
        "needed_ms": 27601,
        "max_ms": 27600,
    }


def test_the_scene_length_is_its_audio_plus_the_render_padding() -> None:
    assert scene_needed_ms(5000) == 5000 + CLIP_PADDING_MS


def test_a_clip_covers_a_scene_it_can_be_trimmed_or_slowed_to() -> None:
    assert covers_duration([8], 9200, max_slowdown=1.15)
    assert not covers_duration([8], 9201, max_slowdown=1.15)
    assert covers_duration([8, 6], 1000, max_slowdown=1.15)


def test_a_plan_needs_allowed_lengths_and_a_positive_length() -> None:
    with pytest.raises(ValueError):
        plan_clip(1000, (), max_slowdown=1.15, max_segments=3)
    with pytest.raises(ValueError):
        plan_clip(0, LITE_720P, max_slowdown=1.15, max_segments=3)
