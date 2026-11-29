"""Chapter times from the render's scene timeline, by YouTube's rules (pure)."""

from app.providers.base import GeneratedChapter
from app.services.publish_service import chapters_from, thumbnail_prompt

TIMELINE = [
    {"scene_id": f"s{index}", "start_ms": start, "end_ms": end}
    for index, (start, end) in enumerate(
        [(0, 7000), (7000, 15000), (15000, 24000), (24000, 31000), (31000, 42000)]
    )
]


def _chapter(first_scene: int, title: str) -> GeneratedChapter:
    return GeneratedChapter(first_scene=first_scene, title=title)


def test_chapters_start_at_their_first_scene_and_the_first_at_zero() -> None:
    chapters = chapters_from(
        [_chapter(2, "Start"), _chapter(3, "Middle"), _chapter(5, "End")], TIMELINE
    )

    assert chapters == [
        {"start_ms": 0, "title": "Start"},
        {"start_ms": 15000, "title": "Middle"},
        {"start_ms": 31000, "title": "End"},
    ]


def test_a_chapter_under_ten_seconds_is_merged_and_too_few_means_none() -> None:
    chapters = chapters_from([_chapter(1, "A"), _chapter(2, "B"), _chapter(4, "C")], TIMELINE)

    # B starts 7 s after A: merged; A and C are left, fewer than 3.
    assert chapters == []


def test_without_a_timeline_there_are_no_chapters() -> None:
    assert chapters_from([_chapter(1, "A"), _chapter(2, "B"), _chapter(3, "C")], []) == []


def test_the_thumbnail_asks_for_its_title_as_text() -> None:
    prompt = thumbnail_prompt(title="Why the sea is salty", style_prompt="watercolour")

    assert "“Why the sea is salty”" in prompt
    assert prompt.startswith("Visual style: watercolour.")
