"""M36: the speech check does not flag spacing inside compounds, apostrophes, case, or the
pronunciation list's respellings."""

import pytest

from app.media.speech_check import compare_speech


@pytest.mark.parametrize(
    ("expected", "heard"),
    [
        ("Kitab masa üstü qalıb.", "Kitab masaüstü qalıb."),
        ("Kitab masaüstü qalıb.", "kitab masa üstü qalıb"),
        ("Ali'nin evi böyükdür.", "Alinin evi BÖYÜKDÜR"),
        ("Ali\u2019nin evi böyükdür.", "Ali`nin evi böyükdür."),
        ("İstanbul gözəldir.", "istanbul gözəldir"),
    ],
)
def test_these_are_not_differences(expected: str, heard: str) -> None:
    result = compare_speech(expected, heard)

    assert result.differing_count == 0
    assert not result.is_flagged


def test_a_respelling_counts_as_the_word() -> None:
    result = compare_speech(
        "Kama bu gün gəldi.", "Qama bu gün gəldi.", respellings=[("Kama", "Qama")]
    )

    assert result.differing_count == 0


def test_a_multi_word_respelling_counts_as_the_word() -> None:
    result = compare_speech("Günay gəldi.", "Gyu nay gəldi.", respellings=[("Günay", "Gyu nay")])

    assert result.differing_count == 0


def test_a_real_difference_is_still_found() -> None:
    result = compare_speech("Kitab masa üstü qalıb.", "Qələm masa üstü qalıb.")

    assert result.misread == [("kitab", "qələm")]


def test_a_cut_ending_is_still_found() -> None:
    result = compare_speech("Bir iki üç dörd beş.", "Bir iki üç")

    assert result.is_cut_off


def test_a_cast_name_heard_differently_is_not_counted() -> None:
    """M37: Gemini's transcript hears "Kama" as "Kəma" or "Koma"; the check mishears
    names, so they are listed apart and never flag the speech."""
    comparison = compare_speech(
        "Kama oyandı. Kamanın pişiyi yatırdı.",
        "Kəma oyandı. Komanın pişiyi yatırdı.",
        names=["Kama"],
    )
    assert comparison.misread == []
    assert comparison.misheard_names == [("kama", "kəma"), ("kamanın", "komanın")]
    assert not comparison.is_flagged
