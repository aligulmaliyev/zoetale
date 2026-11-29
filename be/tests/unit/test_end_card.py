"""M45: the end card's ffmpeg arguments, and each builder with and without the card."""

from pathlib import Path

from app.media.end_card import END_CARD_GROUND, build_end_card_arguments, end_card_frame_count
from app.media.ffmpeg import (
    build_compilation_arguments,
    build_compilation_loudness_arguments,
    build_final_render_arguments,
    build_short_arguments,
    fade_out_filter,
)


def _graph(arguments: list[str]) -> str:
    return arguments[arguments.index("-filter_complex") + 1]


def test_the_end_card_is_the_stings_first_1_6_seconds_fitted_and_silent() -> None:
    arguments = build_end_card_arguments(
        output_path=Path("card.mkv"), width_px=720, height_px=1280, source_path=Path("sting.mp4")
    )
    graph = _graph(arguments)
    assert "trim=end=1.600" in graph
    assert "scale=720:1280:force_original_aspect_ratio=decrease" in graph
    assert f"pad=720:1280:(ow-iw)/2:(oh-ih)/2:color={END_CARD_GROUND}" in graph
    assert arguments[arguments.index("-frames:v") + 1] == str(end_card_frame_count()) == "48"
    assert "anullsrc=r=48000:cl=stereo" in arguments
    assert arguments[arguments.index("-c:a") + 1] == "pcm_s16le"
    assert arguments[-1] == "card.mkv"


def test_the_fade_ends_where_the_card_starts() -> None:
    assert fade_out_filter(12_000) == "afade=t=out:st=11.800:d=0.200"
    assert fade_out_filter(100) == "afade=t=out:st=0.000:d=0.200"


def test_the_final_render_fades_only_with_an_end_card() -> None:
    common = {
        "concat_list_path": Path("concat.txt"),
        "output_path": Path("out.mp4"),
        "audio_filter": "loudnorm=I=-16",
    }
    without = build_final_render_arguments(**common)  # type: ignore[arg-type]
    assert without[without.index("-af") + 1] == "loudnorm=I=-16"
    assert not any("afade" in argument for argument in without)

    with_card = build_final_render_arguments(**common, fade_out_end_ms=9_000)  # type: ignore[arg-type]
    assert with_card[with_card.index("-af") + 1] == ("loudnorm=I=-16,afade=t=out:st=8.800:d=0.200")

    with_bed = build_final_render_arguments(
        **common,  # type: ignore[arg-type]
        bed_path=Path("bed.wav"),
        fade_out_end_ms=9_000,
    )
    assert "loudnorm=I=-16,afade=t=out:st=8.800:d=0.200[a]" in _graph(with_bed)


def test_a_compilation_cuts_episode_end_cards_and_fades_before_its_own() -> None:
    parts = [Path("card-1.mkv"), Path("episode-1.mp4"), Path("end-card.mkv")]
    arguments = build_compilation_arguments(
        part_paths=parts,
        output_path=Path("out.mp4"),
        width_px=1280,
        height_px=720,
        audio_filter="loudnorm",
        part_end_ms=[None, 10_400, None],
        fade_out_end_ms=13_400,
    )
    graph = _graph(arguments)
    assert "[0:v:0]scale=" in graph
    assert "[1:v:0]trim=end=10.400,setpts=PTS-STARTPTS,scale=" in graph
    assert "[1:a:0]atrim=end=10.400,asetpts=PTS-STARTPTS,aresample=" in graph
    assert "[2:v:0]scale=" in graph
    assert "[joined]loudnorm,afade=t=out:st=13.200:d=0.200[a]" in graph

    measured = _graph(
        build_compilation_loudness_arguments(
            part_paths=parts,
            measure_filter="loudnorm=print_format=json",
            part_end_ms=[None, 10_400, None],
        )
    )
    assert "[1:a:0]atrim=end=10.400" in measured


def test_a_compilation_without_an_end_card_is_as_before() -> None:
    arguments = build_compilation_arguments(
        part_paths=[Path("episode-1.mp4")],
        output_path=Path("out.mp4"),
        width_px=1280,
        height_px=720,
        audio_filter="loudnorm",
    )
    graph = _graph(arguments)
    assert "trim" not in graph and "afade" not in graph


def test_a_short_appends_the_card_only_when_given_one() -> None:
    common = {
        "render_path": Path("render.mp4"),
        "output_path": Path("short.mp4"),
        "ranges_ms": [(0, 4_000), (6_000, 9_000)],
        "width_px": 720,
        "height_px": 1280,
        "framing": "blur",
        "captions_file_name": "captions.ass",
    }
    without = build_short_arguments(**common)  # type: ignore[arg-type]
    assert without.count("-i") == 1
    assert "afade" not in _graph(without)
    assert without[without.index("-map") + 1] == "[captioned]"

    with_card = build_short_arguments(**common, end_card_path=Path("end-card.mkv"))  # type: ignore[arg-type]
    graph = _graph(with_card)
    assert with_card.count("-i") == 2 and "end-card.mkv" in with_card
    # The captions burn in before the card; the cut's sound fades out over its last 200 ms.
    assert "[captioned]fps=30,setsar=1[shot]" in graph
    assert "afade=t=out:st=6.800:d=0.200[faded]" in graph
    assert "[shot][faded][cardv][carda]concat=n=2:v=1:a=1[withcard][withsound]" in graph
    maps = [with_card[index + 1] for index, value in enumerate(with_card) if value == "-map"]
    assert maps == ["[withcard]", "[withsound]"]
