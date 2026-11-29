import itertools

import pytest

from app.media.subtitles import build_proportional_srt, parse_srt, split_sentences


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("One. Two! Three?", ["One.", "Two!", "Three?"]),
        ("No end punctuation", ["No end punctuation"]),
        ("Pi is 3.14 today. Ok", ["Pi is 3.14 today.", "Ok"]),
        ('"Ready?" she asked. Go.', ['"Ready?" she asked.', "Go."]),
        ("Wait… then go. Next.", ["Wait… then go.", "Next."]),
        ("Salam, dünya!  Bu   gözəldir.\nİrəli!", ["Salam, dünya!", "Bu gözəldir.", "İrəli!"]),
        ("\u4f60\u597d\u3002\u518d\u89c1\uff01", ["\u4f60\u597d\u3002\u518d\u89c1\uff01"]),
        ("\u4f60\u597d\u3002 \u518d\u89c1\uff01", ["\u4f60\u597d\u3002", "\u518d\u89c1\uff01"]),
        ("   ", []),
    ],
)
def test_split_sentences(text: str, sentences: list[str]) -> None:
    assert split_sentences(text) == sentences


def test_duration_is_shared_in_proportion_to_sentence_length() -> None:
    # 10 and 30 non-space characters: a quarter and three quarters of the audio.
    srt = build_proportional_srt("Aaaaa bbbb. Cccccccccc dddddddddd eeeeeeeee.", 4000)

    cues = parse_srt(srt)
    assert [(cue.start_ms, cue.end_ms) for cue in cues] == [(0, 1000), (1000, 4000)]
    assert [cue.text for cue in cues] == ["Aaaaa bbbb.", "Cccccccccc dddddddddd eeeeeeeee."]


def test_cues_touch_and_the_last_ends_at_the_duration() -> None:
    srt = build_proportional_srt("A. Bb. Ccc. Dddd. Eeeee. Ffffff. G.", 1001)

    cues = parse_srt(srt)
    assert cues[0].start_ms == 0
    assert cues[-1].end_ms == 1001
    for previous, current in itertools.pairwise(cues):
        assert previous.end_ms == current.start_ms
        assert current.end_ms >= current.start_ms


def test_single_sentence_spans_the_whole_audio() -> None:
    assert build_proportional_srt("Just one line", 2500) == (
        "1\n00:00:00,000 --> 00:00:02,500\nJust one line\n"
    )


@pytest.mark.parametrize(("text", "duration_ms"), [("", 1000), ("  ", 1000), ("Hi.", 0)])
def test_nothing_to_show_gives_empty_srt(text: str, duration_ms: int) -> None:
    assert build_proportional_srt(text, duration_ms) == ""
