"""The ambience gain curve (shared with the Animation preview: `lib/clip-preview.test.ts`
checks the same vectors), speech intervals, and the ffmpeg arguments that apply it."""

import itertools
from pathlib import Path

import pytest

from app.db.enums import MouthMotion
from app.media.ambience import (
    AmbienceMix,
    ambience_gain_db,
    ambience_volume_expression,
    dialogue_speech_intervals,
    duck_amount,
    narration_speech_intervals,
)
from app.media.dialogue import DialogueSegment
from app.media.ffmpeg import (
    PLACEHOLDER_AMBIENCE_SOURCE,
    AmbienceSegment,
    build_ambience_arguments,
    build_ambience_loudness_arguments,
    build_placeholder_video_arguments,
    build_scene_from_clip_arguments,
)
from app.media.loudness import (
    LoudnessMeasurement,
    LoudnessTargets,
    measure_filter,
    normalize_filter,
)
from app.services.animation_service import build_video_prompt

MIX = AmbienceMix(level_db=-18, duck_db=-10, ramp_ms=150)
INTERVALS = [(1000, 2000), (2100, 2500)]

# The same vectors are checked in the frontend (`ambienceGainDb`).
GAIN_VECTORS = [
    (0, -18.0),
    (850, -18.0),
    (925, -23.0),
    (1000, -28.0),
    (1500, -28.0),
    (2050, -24.666667),  # a 100 ms gap between lines: only partly recovers
    (2500, -28.0),
    (2575, -23.0),
    (2650, -18.0),
    (4000, -18.0),
]


@pytest.mark.parametrize(("time_ms", "gain_db"), GAIN_VECTORS)
def test_the_gain_curve(time_ms: int, gain_db: float) -> None:
    assert ambience_gain_db(time_ms, INTERVALS, MIX) == pytest.approx(gain_db, abs=1e-6)


def test_no_speech_no_ducking() -> None:
    assert ambience_gain_db(500, [], MIX) == -18
    assert duck_amount(500, [(0, 1000)], ramp_ms=0) == 1  # a zero ramp is one millisecond


def test_speech_intervals() -> None:
    assert narration_speech_intervals(4200) == [(0, 4200)]
    assert narration_speech_intervals(0) == []
    segments = [
        DialogueSegment(offset_ms=0, duration_ms=1000, gap_ms=350),
        DialogueSegment(offset_ms=1350, duration_ms=800, gap_ms=0),
    ]
    assert dialogue_speech_intervals(segments) == [(0, 1000), (1350, 2150)]


def test_the_volume_expression_is_the_same_curve() -> None:
    expression = ambience_volume_expression([(1000, 2000)], MIX)
    assert expression == ("pow(10,(-18+-10*clip(min((t-0.850)/0.150,(2.150-t)/0.150),0,1))/20)")
    two = ambience_volume_expression(INTERVALS, MIX)
    assert two.startswith("pow(10,(-18+-10*max(clip(") and two.count("clip(") == 2
    assert ambience_volume_expression([], MIX) == "pow(10,(-18+-10*0)/20)"


def test_a_scene_mixes_its_ambience_under_the_speech() -> None:
    arguments = build_scene_from_clip_arguments(
        clip_path=Path("/s/clip.mp4"),
        clip_duration_ms=4000,
        audio_path=Path("/s/voice.mp3"),
        output_path=Path("/s/out.mkv"),
        audio_duration_ms=4300,  # 4.6 s scene: the 4 s clip is slowed down 15 %
        width_px=1280,
        height_px=720,
        ambience_path=Path("/s/clip.ambience.m4a"),
        ambience_volume="pow(10,-18/20)",
    )

    assert [arguments[index + 1] for index, item in enumerate(arguments) if item == "-i"] == [
        "/s/clip.mp4",
        "/s/voice.mp3",
        "/s/clip.ambience.m4a",
    ]
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "[1:a]" in graph and "[speech]" in graph
    assert "[2:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo," in graph
    assert "atempo=0.869565" in graph  # stretched like the video (4.6 s from 4 s)
    assert "apad=whole_dur=4.600000,atrim=end=4.600000" in graph
    assert "volume='pow(10,-18/20)':eval=frame[amb]" in graph
    assert "[speech][amb]amix=inputs=2:duration=first:normalize=0," in graph
    assert graph.endswith("aformat=sample_fmts=s16:channel_layouts=stereo[a]")


def test_without_ambience_the_scene_has_only_its_speech() -> None:
    arguments = build_scene_from_clip_arguments(
        clip_path=Path("/s/clip.mp4"),
        clip_duration_ms=4000,
        audio_path=Path("/s/voice.mp3"),
        output_path=Path("/s/out.mkv"),
        audio_duration_ms=3000,
        width_px=1280,
        height_px=720,
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert arguments.count("-i") == 2 and "amix" not in graph and "[2:a]" not in graph


def test_an_ambience_needs_its_curve() -> None:
    with pytest.raises(ValueError):
        build_scene_from_clip_arguments(
            clip_path=Path("c.mp4"),
            clip_duration_ms=4000,
            audio_path=Path("v.mp3"),
            output_path=Path("o.mkv"),
            audio_duration_ms=3000,
            width_px=1,
            height_px=1,
            ambience_path=Path("a.m4a"),
        )


def test_the_ambience_file_joins_each_segment_at_its_video_length() -> None:
    arguments = build_ambience_arguments(
        segments=[
            AmbienceSegment(Path("/c/segment-0.mp4"), 8000, has_audio=True),
            AmbienceSegment(Path("/c/segment-1.mp4"), 5960, has_audio=False),
            AmbienceSegment(Path("/c/segment-2.mp4"), 4000, has_audio=True),
        ],
        output_path=Path("/c/v1.ambience.m4a"),
    )

    graph = arguments[arguments.index("-filter_complex") + 1]
    assert [arguments[index + 1] for index, item in enumerate(arguments) if item == "-i"] == [
        "/c/segment-0.mp4",
        "/c/segment-2.mp4",
    ]
    assert "[0:a:0]" in graph and "apad=whole_dur=8.000,atrim=end=8.000" in graph
    assert "anullsrc=r=48000:cl=stereo,atrim=end=5.960" in graph  # a silent segment
    assert "[1:a:0]" in graph and "atrim=end=4.000" in graph
    assert "[a0][a1][a2]concat=n=3:v=0:a=1[out]" in graph
    assert ("-c:a", "aac") in set(itertools.pairwise(arguments))
    assert arguments[-1] == "/c/v1.ambience.m4a"


def test_segments_without_sound_make_no_ambience() -> None:
    with pytest.raises(ValueError, match="No segment has sound"):
        build_ambience_arguments(
            segments=[AmbienceSegment(Path("s.mp4"), 4000, has_audio=False)],
            output_path=Path("a.m4a"),
        )


def test_the_placeholder_clip_has_a_quiet_ambience() -> None:
    arguments = build_placeholder_video_arguments(width_px=64, height_px=36, duration_ms=4000)
    assert PLACEHOLDER_AMBIENCE_SOURCE.format(seconds=4) in arguments
    assert "-an" not in arguments and ("-map", "1:a:0") in set(itertools.pairwise(arguments))


def test_the_wan_prompt_has_no_sound_line() -> None:
    """Wan makes no sound (M27): the place's sounds are kept apart (`ambience_prompt`)."""
    prompt = build_video_prompt(
        motion_prompt="The lamb jumps.",
        style_prompt="",
        mouth_motion=MouthMotion.talking,
        aspect_ratio="16:9",
    )
    assert "audio" not in prompt.lower() and "ambient" not in prompt.lower()


@pytest.mark.parametrize("mouth_motion", list(MouthMotion))
def test_the_video_prompt_never_asks_for_speech(mouth_motion: MouthMotion) -> None:
    """An AI clip is not lip-synced: the prompt never names speech, which cues talking."""
    prompt = build_video_prompt(
        motion_prompt="The lamb jumps.",
        style_prompt="",
        mouth_motion=mouth_motion,
        aspect_ratio="16:9",
    )
    # Not even to forbid them: naming voices or dialogue cues them.
    for word in ("speak", "talk", "says", "voice", "dialogue", "conversation", "silent"):
        assert word not in prompt.lower()


REFERENCE = LoudnessTargets(integrated_lufs=-20, true_peak_dbtp=-2, loudness_range_lu=20)
QUIET = LoudnessMeasurement(
    integrated_lufs=-48.1,
    true_peak_dbtp=-31.7,
    loudness_range_lu=0.7,
    threshold_lufs=-58.1,
    target_offset_lu=0.0,
)
LOOPED_SOUND = [AmbienceSegment(Path("/c/raw.mp3"), 40000, has_audio=True, is_looped=True)]


def _graph(arguments: list[str]) -> str:
    return arguments[arguments.index("-filter_complex") + 1]


def test_a_stored_sound_is_normalized_after_its_segments_are_joined_and_encoded_once() -> None:
    arguments = build_ambience_arguments(
        segments=LOOPED_SOUND,
        output_path=Path("/c/sound.m4a"),
        loudness_filter=normalize_filter(REFERENCE, QUIET),
    )

    assert _graph(arguments).endswith(
        "concat=n=1:v=0:a=1,loudnorm=I=-20:TP=-2:LRA=20:measured_I=-48.10:measured_TP=-31.70"
        ":measured_LRA=0.70:measured_thresh=-58.10:offset=0.00:linear=true:print_format=none,"
        "aresample=48000,aformat=channel_layouts=stereo[out]"
    )
    assert arguments.count("-c:a") == 1 and ("-c:a", "aac") in set(itertools.pairwise(arguments))
    assert arguments[-1] == "/c/sound.m4a"


def test_silence_is_stored_as_it_is_never_boosted() -> None:
    graph = _graph(
        build_ambience_arguments(
            segments=LOOPED_SOUND,
            output_path=Path("/c/sound.m4a"),
            loudness_filter=normalize_filter(REFERENCE, None),
        )
    )

    assert "loudnorm" not in graph
    assert graph.endswith("concat=n=1:v=0:a=1,aresample=48000,aformat=channel_layouts=stereo[out]")


def test_without_a_loudness_filter_the_sound_is_stored_as_before() -> None:
    graph = _graph(build_ambience_arguments(segments=LOOPED_SOUND, output_path=Path("/c/s.m4a")))

    assert graph.endswith("concat=n=1:v=0:a=1[out]")


def test_the_loudness_pass_measures_exactly_the_sound_that_is_stored() -> None:
    measuring = build_ambience_loudness_arguments(
        segments=LOOPED_SOUND, measure_filter=measure_filter(REFERENCE)
    )
    storing = build_ambience_arguments(segments=LOOPED_SOUND, output_path=Path("/c/s.m4a"))

    # The same inputs (the loop included) and the same graph, then the measurement.
    assert measuring[: measuring.index("-filter_complex")][-4:] == [
        "-stream_loop",
        "-1",
        "-i",
        "/c/raw.mp3",
    ]
    assert _graph(measuring) == _graph(storing).removesuffix("[out]") + (
        ",loudnorm=I=-20:TP=-2:LRA=20:print_format=json[out]"
    )
    # The JSON report is printed at log level info; nothing is written.
    assert ("-loglevel", "info") in set(itertools.pairwise(measuring))
    assert measuring[-3:] == ["-f", "null", "-"]
