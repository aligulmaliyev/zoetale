"""Cartoon media helpers: dialogue timing, the dialogue ffmpeg builder, speaker subtitles,
default character voices, and character references sent to Gemini."""

import base64
import uuid
from pathlib import Path

import pytest

from app.media.dialogue import DialogueSegment, dialogue_duration_ms, dialogue_segments
from app.media.ffmpeg import build_dialogue_audio_arguments, run_ffmpeg
from app.media.probe import probe_duration_ms
from app.media.subtitles import label_srt, parse_srt
from app.providers.base import GeneratedImage, Voice
from app.providers.gemini_image import build_image_input
from app.services.voice_service import pick_character_voices

ADA, MAX = uuid.uuid4(), uuid.uuid4()


# --- Dialogue timing ----------------------------------------------------------------------


def test_gaps_depend_on_whether_the_speaker_changes() -> None:
    segments = dialogue_segments(
        [None, ADA, ADA, MAX],
        [1000, 800, 600, 900],
        same_speaker_gap_ms=350,
        speaker_change_gap_ms=550,
    )

    assert segments == [
        DialogueSegment(offset_ms=0, duration_ms=1000, gap_ms=550),
        DialogueSegment(offset_ms=1550, duration_ms=800, gap_ms=350),
        DialogueSegment(offset_ms=2700, duration_ms=600, gap_ms=550),
        DialogueSegment(offset_ms=3850, duration_ms=900, gap_ms=0),
    ]
    assert dialogue_duration_ms(segments) == 4750


def test_consecutive_narrator_lines_count_as_one_speaker() -> None:
    segments = dialogue_segments(
        [None, None], [500, 500], same_speaker_gap_ms=350, speaker_change_gap_ms=550
    )

    assert [segment.gap_ms for segment in segments] == [350, 0]


def test_a_single_line_has_no_gap() -> None:
    segments = dialogue_segments([ADA], [700], same_speaker_gap_ms=350, speaker_change_gap_ms=550)

    assert dialogue_duration_ms(segments) == 700


def test_speakers_and_durations_must_match() -> None:
    with pytest.raises(ValueError, match="speaker and a duration"):
        dialogue_segments([ADA], [1, 2], same_speaker_gap_ms=0, speaker_change_gap_ms=0)


# --- ffmpeg builder -----------------------------------------------------------------------


def test_dialogue_arguments_trim_pad_and_concat_each_line() -> None:
    arguments = build_dialogue_audio_arguments(
        line_audio_paths=[Path("/a.mp3"), Path("/b.mp3")],
        segment_lengths_ms=[(1000, 550), (800, 0)],
        output_path=Path("/out.wav"),
    )

    assert arguments[arguments.index("-i") + 1] == "/a.mp3"
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "[0:a]aresample=48000," in graph
    assert "atrim=end=1.000,apad=whole_dur=1.550" in graph
    assert "atrim=end=0.800,apad=whole_dur=0.800" in graph
    assert graph.endswith("[a0][a1]concat=n=2:v=0:a=1[out]")
    assert arguments[-3:] == ["-c:a", "pcm_s16le", "/out.wav"]


def test_dialogue_arguments_need_one_length_per_file() -> None:
    with pytest.raises(ValueError, match="Every line"):
        build_dialogue_audio_arguments(
            line_audio_paths=[Path("/a.mp3")], segment_lengths_ms=[], output_path=Path("/o.wav")
        )


async def _tone(path: Path, duration_ms: int) -> Path:
    arguments = [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration_ms / 1000:.3f}",
        "-c:a",
        "libmp3lame",
        str(path),
    ]
    await run_ffmpeg(arguments, timeout_seconds=30)
    return path


async def test_assembled_dialogue_is_exactly_the_planned_length(tmp_path: Path) -> None:
    first = await _tone(tmp_path / "a.mp3", 700)
    second = await _tone(tmp_path / "b.mp3", 500)
    output = tmp_path / "dialogue.wav"

    await run_ffmpeg(
        build_dialogue_audio_arguments(
            line_audio_paths=[first, second],
            segment_lengths_ms=[(700, 550), (500, 0)],
            output_path=output,
        ),
        timeout_seconds=30,
    )

    assert abs(await probe_duration_ms(output) - 1750) <= 5


# --- Speaker subtitles --------------------------------------------------------------------


def test_every_cue_gets_the_speaker_name() -> None:
    srt = "1\n00:00:00,000 --> 00:00:01,000\nHi.\n\n2\n00:00:01,000 --> 00:00:02,000\nBye.\n"

    labelled = parse_srt(label_srt(srt, "Ada"))

    assert [cue.text for cue in labelled] == ["Ada: Hi.", "Ada: Bye."]
    assert [(cue.start_ms, cue.end_ms) for cue in labelled] == [(0, 1000), (1000, 2000)]


def test_narrator_subtitles_have_no_prefix() -> None:
    srt = "1\n00:00:00,000 --> 00:00:01,000\nOnce upon a time.\n"

    assert label_srt(srt, None) == srt


# --- Default character voices -------------------------------------------------------------

_EDGE_VOICES = [
    Voice("Puck", "en-US", "Male", "Guy"),
    Voice("Kore", "en-US", "Female", "Aria"),
    Voice("en-US-JennyNeural", "en-US", "Female", "Jenny"),
]


def test_voices_match_gender_and_avoid_the_narrator() -> None:
    picked = pick_character_voices(
        ["female", "male", "female"], _EDGE_VOICES, narrator_voice="Kore"
    )

    assert picked == ["en-US-JennyNeural", "Puck", "Kore"]


def test_voices_repeat_only_when_there_are_too_few() -> None:
    picked = pick_character_voices(["male", "male"], _EDGE_VOICES[:1], narrator_voice="Kore")

    assert picked == ["Puck", "Puck"]


def test_voices_without_gender_match_anything() -> None:
    gemini = [Voice("Kore", "multilingual", None, "Kore"), Voice("Puck", "multilingual", None, "P")]

    picked = pick_character_voices(["female", "neutral"], gemini, narrator_voice="Kore")

    assert picked == ["Puck", "Kore"]


def test_without_voices_characters_use_the_narrator_voice() -> None:
    assert pick_character_voices(["male"], [], narrator_voice="Kore") == ["Kore"]


# --- Character references to Gemini -------------------------------------------------------


def test_character_references_follow_the_prompt_in_order() -> None:
    parts = build_image_input(
        "Ada and Max",
        None,
        [GeneratedImage(b"ada", "image/png"), GeneratedImage(b"max", "image/jpeg")],
    )

    assert parts[0] == {"type": "text", "text": "Ada and Max"}
    assert [base64.b64decode(part["data"]) for part in parts[1:]] == [b"ada", b"max"]
    assert [part["mime_type"] for part in parts[1:]] == ["image/png", "image/jpeg"]
