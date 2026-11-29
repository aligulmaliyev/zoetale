import itertools
from pathlib import Path

import pytest

from app.media.ffmpeg import (
    CLIP_PADDING_MS,
    SPEECH_TO_STEREO,
    _filter_name,
    build_camera_motion_filter,
    build_concat_list,
    build_concat_loudness_arguments,
    build_final_render_arguments,
    build_join_segments_arguments,
    build_last_frame_arguments,
    build_scene_from_clip_arguments,
    build_silent_mp3_arguments,
    build_wav_to_mp3_arguments,
    build_zoompan_filter,
    camera_motion_for,
    clip_frame_count,
    clip_speed_factor,
    frames_to_seconds,
)


def test_filter_name_is_read_from_filter_rows_only() -> None:
    assert _filter_name(" .S gradients         |->V       Draw a gradients.") == "gradients"
    assert (
        _filter_name(" TSC drawtext          V->V       Draw text on top of video.") == "drawtext"
    )
    assert _filter_name("Filters:") is None
    assert _filter_name("  T.. = Timeline support") is None


def test_clip_frame_count_adds_padding_and_rounds_to_frames() -> None:
    assert CLIP_PADDING_MS == 300
    assert clip_frame_count(5000) == 159  # 5.3 s at 30 fps
    assert clip_frame_count(1234) == 46  # 1.534 s -> 46.02 frames
    assert frames_to_seconds(159) == "5.300000"


def test_zoompan_filter_upscales_before_zooming_and_outputs_render_size() -> None:
    zoom_filter = build_zoompan_filter(width_px=1920, height_px=1080, frame_count=151)

    steps = zoom_filter.split(",")
    assert steps[0] == "scale=7680:4320:force_original_aspect_ratio=increase"
    assert steps[1] == "crop=7680:4320"
    zoompan = next(step for step in steps if step.startswith("zoompan="))
    assert steps.index(zoompan) > steps.index("crop=7680:4320")
    assert "z='1+0.00100000*on'" in zoompan  # 1.0 -> 1.15 over 150 steps
    assert ":d=151:s=1920x1080:fps=30" in zoompan
    assert steps[-1] == "format=yuv420p"


def test_a_scene_is_cut_from_its_clip_with_its_own_padded_audio() -> None:
    arguments = build_scene_from_clip_arguments(
        clip_path=Path("/s/clip.mp4"),
        clip_duration_ms=6000,
        audio_path=Path("/s/audio.mp3"),
        output_path=Path("/s/work/clip-000.mkv"),
        audio_duration_ms=5000,
        width_px=720,
        height_px=1280,
    )

    assert arguments[arguments.index("-i") + 1] == "/s/clip.mp4"
    assert arguments.count("-i") == 2
    graph = arguments[arguments.index("-filter_complex") + 1]
    video_graph, audio_graph = graph.split(";")
    assert video_graph.startswith("[0:v]scale=720:1280:force_original_aspect_ratio=increase")
    # A 6 s clip is longer than the 5.3 s scene: trimmed, not sped up.
    assert "setpts=1.000000*(PTS-STARTPTS)" in video_graph
    assert "fps=30" in video_graph and video_graph.endswith("[v]")
    assert audio_graph.startswith("[1:a]") and audio_graph.endswith("[a]")
    assert "apad=whole_dur=5.300000,atrim=end=5.300000" in audio_graph
    # Mono speech on both channels at full level (no -3 dB centre-channel upmix).
    assert f"aformat=sample_fmts=s16,{SPEECH_TO_STEREO}," in audio_graph
    assert SPEECH_TO_STEREO == "aformat=channel_layouts=mono,pan=stereo|c0=c0|c1=c0"
    assert "channel_layouts=stereo" not in audio_graph
    assert arguments[arguments.index("-frames:v") + 1] == "159"
    assert _option_values(arguments) >= {
        ("-c:v", "libx264"),
        ("-pix_fmt", "yuv420p"),
        ("-r", "30"),
        ("-c:a", "pcm_s16le"),
    }
    assert arguments[-1] == "/s/work/clip-000.mkv"


def test_a_short_clip_is_slowed_down_to_fill_its_scene() -> None:
    arguments = build_scene_from_clip_arguments(
        clip_path=Path("/s/clip.mp4"),
        clip_duration_ms=8000,
        audio_path=Path("/s/audio.mp3"),
        output_path=Path("/s/out.mkv"),
        audio_duration_ms=8900,
        width_px=1280,
        height_px=720,
    )

    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "setpts=1.150000*(PTS-STARTPTS)" in graph  # 9.2 s from 8 s
    assert clip_speed_factor(8000, 9200) == pytest.approx(1.15)
    assert clip_speed_factor(9000, 5300) == 1.0


def test_video_segments_are_joined_without_audio() -> None:
    arguments = build_join_segments_arguments(
        concat_list_path=Path("/s/list.txt"), output_path=Path("/s/clip.mp4")
    )

    assert "-an" in arguments
    assert arguments[arguments.index("-f") + 1] == "concat"
    assert arguments[-1] == "/s/clip.mp4"


def test_the_last_frame_is_read_from_the_end() -> None:
    arguments = build_last_frame_arguments(
        video_path=Path("/s/segment-0.mp4"), output_path=Path("/s/segment-0-last.png")
    )

    assert arguments[arguments.index("-sseof") + 1] == "-1"
    assert arguments[arguments.index("-update") + 1] == "1"


def test_concat_list_quotes_and_escapes_paths() -> None:
    content = build_concat_list([Path("/work/clip-000.mkv"), Path("/work/it's.mkv")])
    assert content == "file '/work/clip-000.mkv'\nfile '/work/it'\\''s.mkv'\n"


def test_final_render_copies_video_and_encodes_aac_with_faststart() -> None:
    arguments = build_final_render_arguments(
        concat_list_path=Path("/t/clips.txt"),
        output_path=Path("/t/output.mp4"),
        audio_filter="loudnorm=I=-16,aresample=48000",
    )

    assert arguments[arguments.index("-f") + 1] == "concat"
    assert arguments[arguments.index("-i") + 1] == "/t/clips.txt"
    assert _option_values(arguments) >= {
        ("-c:v", "copy"),
        ("-c:a", "aac"),
        ("-b:a", "192k"),
        ("-movflags", "+faststart"),
        ("-af", "loudnorm=I=-16,aresample=48000"),
    }
    assert "-vf" not in arguments
    assert arguments[-1] == "/t/output.mp4"


def test_final_render_with_subtitles_reencodes_h264() -> None:
    arguments = build_final_render_arguments(
        concat_list_path=Path("/t/clips.txt"),
        output_path=Path("/t/output.mp4"),
        audio_filter="anull",
        subtitle_file_name="subtitles.srt",
    )

    assert arguments[arguments.index("-vf") + 1] == "subtitles=subtitles.srt"
    assert _option_values(arguments) >= {("-c:v", "libx264"), ("-pix_fmt", "yuv420p")}
    assert ("-c:v", "copy") not in _option_values(arguments)


@pytest.mark.parametrize("name", ["../x.srt", "a b.srt", "x:y.srt", "sub's.srt"])
def test_final_render_rejects_unsafe_subtitle_names(name: str) -> None:
    with pytest.raises(ValueError, match="Unsafe"):
        build_final_render_arguments(
            concat_list_path=Path("/t/clips.txt"),
            output_path=Path("/t/output.mp4"),
            audio_filter="anull",
            subtitle_file_name=name,
        )


def _option_values(arguments: list[str]) -> set[tuple[str, str]]:
    return set(itertools.pairwise(arguments))


def test_wav_to_mp3_reads_stdin_and_writes_mono_mp3_to_a_file() -> None:
    arguments = build_wav_to_mp3_arguments(Path("/t/speech.mp3"))

    assert arguments[arguments.index("-i") + 1] == "pipe:0"
    assert arguments[arguments.index("-f") + 1] == "wav"
    assert arguments[arguments.index("-ac") + 1] == "1"
    assert arguments[arguments.index("-codec:a") + 1] == "libmp3lame"
    # A file, never pipe:1: only seekable output gets the MP3's length header.
    assert arguments[-4:] == ["-f", "mp3", "-y", "/t/speech.mp3"]
    assert "pipe:1" not in arguments


def test_silent_mp3_is_written_to_a_file() -> None:
    arguments = build_silent_mp3_arguments(1500, Path("/t/silence.mp3"))

    assert arguments[arguments.index("-t") + 1] == "1.500"
    assert arguments[-4:] == ["-f", "mp3", "-y", "/t/silence.mp3"]
    assert "pipe:1" not in arguments


def test_render_loudness_pass_one_measures_the_joined_audio_only() -> None:
    arguments = build_concat_loudness_arguments(
        concat_list_path=Path("/t/clips.txt"), measure_filter="loudnorm=print_format=json"
    )

    assert arguments[arguments.index("-loglevel") + 1] == "info"
    assert arguments[arguments.index("-i") + 1] == "/t/clips.txt"
    assert _option_values(arguments) >= {
        ("-map", "0:a:0"),
        ("-af", "loudnorm=print_format=json"),
    }
    assert arguments[-3:] == ["-f", "null", "-"]


def test_camera_moves_take_turns_and_stay_inside_the_image() -> None:
    assert [camera_motion_for(position) for position in range(5)] == [
        "zoom_in",
        "pan_right",
        "zoom_out",
        "pan_left",
        "zoom_in",
    ]
    zoom_out = build_camera_motion_filter(
        width_px=1280, height_px=720, frame_count=91, motion="zoom_out"
    )
    assert "zoompan=z='1.15-0.00166667*on'" in zoom_out
    assert ":d=91:s=1280x720:fps=30" in zoom_out
    pan_left = build_camera_motion_filter(
        width_px=720, height_px=1280, frame_count=31, motion="pan_left"
    )
    # The crop travels from the right edge (x = iw - iw/zoom) back to x = 0.
    assert "x='(iw-iw/zoom)*(1-on/30)'" in pan_left
    assert "z='1.12'" in pan_left
