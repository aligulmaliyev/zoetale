"""M34b: image prompts are English: the pure check and the one retry."""

import pytest

from app.services.english_prompts import english_texts
from app.services.prompt_language import flagged_indexes, non_english_words
from tests.fakes.providers import FakeTextProvider


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Wide shot of an old wooden bench in a park at dusk.", []),
        (
            "Medium shot, a boy sits on a köhnə taxta skamya under a tree.",
            ["köhnə"],
        ),
        ("Close-up of a çay glass on the table, steam rising.", ["çay"]),
        ("A girl walks past the Qız qalası tower.", ["Qız", "qalası"]),
        ("Старый дом on a hill, wide shot.", ["Старый", "дом"]),
        ("A café with a naïve mural and a piñata, rôle of light.", []),
        ("A man named Ağa waves.", ["Ağa"]),
        ('A sign reading "Gəncə" over the door.', []),
        ("An ışık bulb and another ışık bulb.", ["ışık"]),
        ("It's the 3rd scene, 1920s style.", []),
    ],
)
def test_non_english_words(text: str, expected: list[str]) -> None:
    assert non_english_words(text) == expected


def test_names_keep_their_own_letters() -> None:
    text = "Ağa and Gülnarə sit by the sea; Ağa laughs."

    assert non_english_words(text, names=["Ağa", "gülnarə"]) == []
    assert non_english_words(text, names=["Ağa"]) == ["Gülnarə"]


def test_flagged_indexes() -> None:
    texts = ["A quiet room.", "A dəniz at night.", "A ship.", "Bir gəmi."]

    assert flagged_indexes(texts) == [1, 3]


async def test_only_flagged_texts_are_sent_once_and_replaced() -> None:
    provider = FakeTextProvider()
    texts = ["A quiet room.", "A boy on a köhnə bench.", "Ağa by the sea."]

    fixed = await english_texts(texts, names=["Ağa"], text_provider=provider)

    assert provider.calls == [{"english": ["A boy on a köhnə bench."], "names": ["Ağa"]}]
    assert fixed == ["A quiet room.", "English: A boy on a köhnə bench.", "Ağa by the sea."]


async def test_english_prompts_make_no_call() -> None:
    provider = FakeTextProvider()

    fixed = await english_texts(["A quiet room."], names=[], text_provider=provider)

    assert (fixed, provider.calls) == (["A quiet room."], [])
