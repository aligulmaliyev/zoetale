"""Which character design views an episode scene image gets as references (§8; pure).

The image model keeps characters consistent from a limited number of reference images
(`IMAGE_MAX_CHARACTER_REFERENCES`, Nano Banana 2: 4 images). The budget is shared
between the characters shown, most important first; each character's views are taken in
`REFERENCE_VIEW_ORDER` (main, three-quarter, side, back).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from app.db.enums import REFERENCE_VIEW_ORDER, CharacterView


@dataclass(frozen=True)
class ShownCharacter:
    """A character shown in a scene and the views it has available (approved now)."""

    character_id: uuid.UUID
    available_views: Sequence[CharacterView]


@dataclass(frozen=True)
class ReferenceView:
    character_id: uuid.UUID
    view: CharacterView


def views_per_character(character_count: int, budget: int) -> list[int]:
    """How many views each shown character gets, in order.

    With `n` characters and a budget of `B`: if `n >= B`, the first `B` get one each and
    the rest none; otherwise each gets `B // n` and the first `B % n` one more.
    """
    if character_count <= 0 or budget <= 0:
        return [0] * max(character_count, 0)
    if character_count >= budget:
        return [1] * budget + [0] * (character_count - budget)
    base, extra = divmod(budget, character_count)
    return [base + 1 if index < extra else base for index in range(character_count)]


def select_reference_views(shown: Sequence[ShownCharacter], budget: int) -> list[ReferenceView]:
    """The views to send, grouped by character in scene order."""
    selected: list[ReferenceView] = []
    for character, count in zip(shown, views_per_character(len(shown), budget), strict=True):
        available = set(character.available_views)
        views = [view for view in REFERENCE_VIEW_ORDER if view in available][:count]
        selected += [ReferenceView(character.character_id, view) for view in views]
    return selected
