"""Word-by-word captions and the captions of a short (pure)."""

from app.media.captions import build_highlight_ass, cue_words, phrases
from app.media.ffmpeg import build_short_arguments
from app.media.short_captions import cues_for_ranges
from app.media.subtitles import SubtitleCue


def test_a_cue_shares_its_time_among_its_words_by_length() -> None:
    words = cue_words(SubtitleCue(start_ms=1000, end_ms=2000, text="a bbb"))

    assert [(word.text, word.start_ms, word.end_ms) for word in words] == [
        ("a", 1000, 1333),
        ("bbb", 1333, 2000),
    ]


def test_phrases_are_short_and_end_at_punctuation() -> None:
    cue = SubtitleCue(start_ms=0, end_ms=6000, text="One two. Three four five six seven eight")

    assert [[word.text for word in phrase] for phrase in phrases([cue])] == [
        ["One", "two."],
        ["Three", "four", "five", "six"],
        ["seven", "eight"],
    ]


def test_the_ass_file_lights_up_each_word_at_the_video_size() -> None:
    ass = build_highlight_ass(
        [SubtitleCue(start_ms=0, end_ms=1200, text="Salam {dünya}")], width_px=720, height_px=1280
    )

    assert "PlayResX: 720\nPlayResY: 1280" in ass
    assert "Dialogue: 0,0:00:00.00,0:00:01.20,Word,,0,0,0,,{\\k" in ass
    # Braces in the text would start override tags.
    assert "(dünya)" in ass and "{dünya}" not in ass


def test_a_shorts_captions_are_clipped_and_moved_to_its_timeline() -> None:
    cues = [
        SubtitleCue(start_ms=0, end_ms=4000, text="Scene one."),
        SubtitleCue(start_ms=4000, end_ms=9000, text="Scene two."),
        SubtitleCue(start_ms=9000, end_ms=12000, text="Scene three."),
    ]

    moved = cues_for_ranges(cues, [(4000, 9000), (11000, 12000)])

    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in moved] == [
        (0, 5000, "Scene two."),
        (5000, 6000, "Scene three."),
    ]


def test_a_short_cuts_each_range_then_frames_and_captions_it() -> None:
    from pathlib import Path

    arguments = build_short_arguments(
        render_path=Path("render.mp4"),
        output_path=Path("short.mp4"),
        ranges_ms=[(1000, 4000), (8000, 9500)],
        width_px=720,
        height_px=1280,
        framing="blur",
        captions_file_name="captions.ass",
    )
    graph = arguments[arguments.index("-filter_complex") + 1]

    assert "[0:v]trim=start=1.000:end=4.000" in graph
    assert "[0:a]atrim=start=8.000:end=9.500" in graph
    assert "concat=n=2:v=1:a=1[cut][sound]" in graph
    assert "boxblur" in graph and "overlay=(W-w)/2:(H-h)/2" in graph
    assert graph.endswith("[framed]subtitles=captions.ass[captioned]")
    assert arguments[arguments.index("-map") + 1] == "[captioned]"
