"""Reference view selection for episode scene images (§8): the budget of character images
is shared by the characters shown, and each character's views go main -> three-quarter ->
side -> back."""

import uuid

import pytest

from app.db.enums import REFERENCE_VIEW_ORDER, CharacterView
from app.services.reference_selection import (
    ReferenceView,
    ShownCharacter,
    select_reference_views,
    views_per_character,
)

MAIN, THREE_QUARTER, SIDE, BACK = REFERENCE_VIEW_ORDER


@pytest.mark.parametrize(
    ("character_count", "expected"),
    [
        (0, []),
        (1, [4]),
        (2, [2, 2]),
        (3, [2, 1, 1]),
        (4, [1, 1, 1, 1]),
        (5, [1, 1, 1, 1, 0]),
        (6, [1, 1, 1, 1, 0, 0]),
    ],
)
def test_the_budget_of_four_is_shared_in_scene_order(
    character_count: int, expected: list[int]
) -> None:
    assert views_per_character(character_count, 4) == expected


def test_other_budgets_follow_the_same_rule() -> None:
    assert views_per_character(2, 3) == [2, 1]
    assert views_per_character(3, 1) == [1, 0, 0]
    assert views_per_character(2, 0) == [0, 0]


def _shown(count: int) -> list[ShownCharacter]:
    return [ShownCharacter(uuid.uuid4(), REFERENCE_VIEW_ORDER) for _ in range(count)]


def test_one_character_sends_every_view_in_order() -> None:
    (only,) = _shown(1)

    assert select_reference_views([only], 4) == [
        ReferenceView(only.character_id, view) for view in (MAIN, THREE_QUARTER, SIDE, BACK)
    ]


def test_two_characters_send_main_and_three_quarter_each() -> None:
    first, second = _shown(2)

    assert select_reference_views([first, second], 4) == [
        ReferenceView(first.character_id, MAIN),
        ReferenceView(first.character_id, THREE_QUARTER),
        ReferenceView(second.character_id, MAIN),
        ReferenceView(second.character_id, THREE_QUARTER),
    ]


def test_three_characters_give_the_most_important_one_an_extra_view() -> None:
    first, second, third = _shown(3)

    assert select_reference_views([first, second, third], 4) == [
        ReferenceView(first.character_id, MAIN),
        ReferenceView(first.character_id, THREE_QUARTER),
        ReferenceView(second.character_id, MAIN),
        ReferenceView(third.character_id, MAIN),
    ]


def test_beyond_the_budget_the_last_characters_get_nothing() -> None:
    shown = _shown(5)

    selected = select_reference_views(shown, 4)

    assert selected == [ReferenceView(item.character_id, MAIN) for item in shown[:4]]


def test_only_available_views_are_sent_and_never_more_than_the_share() -> None:
    partial = ShownCharacter(uuid.uuid4(), [CharacterView.side, CharacterView.main])
    other = ShownCharacter(uuid.uuid4(), [])

    assert select_reference_views([partial, other], 4) == [
        ReferenceView(partial.character_id, MAIN),
        ReferenceView(partial.character_id, SIDE),
    ]
