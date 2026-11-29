"""Pure parts of the export: title card text and arguments, the compilation join, ZIP
names, and the expiry of old ZIPs."""

import os
import time
import uuid
from pathlib import Path

import pytest

from app.media.ffmpeg import build_compilation_arguments, build_compilation_loudness_arguments
from app.media.title_cards import (
    build_title_card_arguments,
    episode_word,
    title_card_line_file_names,
    title_card_lines,
)
from app.services.export_service import delete_expired_exports, zip_entry_stem, zip_file_name
from app.services.media_service import download_file_name, safe_file_stem
from app.storage.local import LocalStorage, export_zip_path


@pytest.mark.parametrize(
    ("language", "word"),
    [
        ("en-US", "Episode"),
        ("az-AZ", "Epizod"),
        ("ru-RU", "Эпизод"),
        ("tr-TR", "Bölüm"),
        ("de-DE", "Episode"),
        ("AZ", "Epizod"),
    ],
)
def test_episode_word_by_primary_subtag(language: str, word: str) -> None:
    assert episode_word(language) == word


def test_title_card_text_in_the_series_language() -> None:
    assert title_card_lines("az-AZ", 3, "Quzu  və canavar") == ["Epizod 3: Quzu və canavar"]


def test_long_title_card_text_is_wrapped() -> None:
    lines = title_card_lines("az-AZ", 12, "Qara quzu və böyük canavarın sirri")
    assert lines == ["Epizod 12: Qara quzu və", "böyük canavarın sirri"]
    assert title_card_line_file_names(2) == ["line-0.txt", "line-1.txt"]


def test_title_card_with_style_background_is_blurred_darkened_and_silent() -> None:
    arguments = build_title_card_arguments(
        width_px=1280,
        height_px=720,
        duration_seconds=3,
        output_path=Path("/work/card.mkv"),
        background_path=Path("/storage/style.png"),
        text_file_names=["line-0.txt"],
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert arguments[arguments.index("-loop") + 1] == "1"
    assert "/storage/style.png" in arguments
    assert "scale=1280:720:force_original_aspect_ratio=increase" in graph
    assert "boxblur=" in graph and "drawbox=" in graph
    assert "drawtext=textfile=line-0.txt:expansion=none" in graph
    assert "anullsrc=r=48000:cl=stereo" in arguments
    assert arguments[arguments.index("-t") + 1] == "3"
    assert arguments[-1] == "/work/card.mkv"


def test_title_card_without_style_image_is_plain_dark_and_may_have_no_text() -> None:
    arguments = build_title_card_arguments(
        width_px=720,
        height_px=1280,
        duration_seconds=2,
        output_path=Path("card.mkv"),
        background_path=None,
        text_file_names=[],
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert any(item.startswith("color=c=0x111827:s=720x1280") for item in arguments)
    assert "drawtext" not in graph and "boxblur" not in graph


def test_title_card_refuses_an_unsafe_text_file_name() -> None:
    with pytest.raises(ValueError, match="Unsafe"):
        build_title_card_arguments(
            width_px=720,
            height_px=1280,
            duration_seconds=2,
            output_path=Path("card.mkv"),
            background_path=None,
            text_file_names=["line-0.txt", "a:b'.txt"],
        )


def test_every_line_of_a_title_card_is_centred_on_its_own() -> None:
    arguments = build_title_card_arguments(
        width_px=1280,
        height_px=720,
        duration_seconds=3,
        output_path=Path("card.mkv"),
        background_path=None,
        text_file_names=["line-0.txt", "line-1.txt"],
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    draws = [item for item in graph.split(",") if item.startswith("drawtext=")]
    # 720 / 12 = 60 px font, 81 px lines: a 162 px block centred vertically.
    assert draws == [
        "drawtext=textfile=line-0.txt:expansion=none:fontcolor=white:fontsize=60"
        ":y_align=font:x=(w-text_w)/2:y=(h-162)/2+0",
        "drawtext=textfile=line-1.txt:expansion=none:fontcolor=white:fontsize=60"
        ":y_align=font:x=(w-text_w)/2:y=(h-162)/2+81",
    ]


def test_compilation_joins_every_part_in_one_format_and_normalizes_the_mix() -> None:
    arguments = build_compilation_arguments(
        part_paths=[Path("card.mkv"), Path("ep1.mp4"), Path("ep2.mp4")],
        output_path=Path("out.mp4"),
        width_px=1280,
        height_px=720,
        audio_filter="loudnorm=I=-16:linear=true,aresample=48000",
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert [arguments[i + 1] for i, item in enumerate(arguments) if item == "-i"] == [
        "card.mkv",
        "ep1.mp4",
        "ep2.mp4",
    ]
    assert graph.count("pad=1280:720") == 3
    assert graph.count("aresample=48000,aformat") == 3
    assert "concat=n=3:v=1:a=1[v][joined]" in graph
    assert graph.endswith("[joined]loudnorm=I=-16:linear=true,aresample=48000[a]")
    assert "+faststart" in arguments and arguments[-1] == "out.mp4"


def test_compilation_needs_a_part() -> None:
    with pytest.raises(ValueError):
        build_compilation_arguments(
            part_paths=[], output_path=Path("o.mp4"), width_px=1, height_px=1, audio_filter="anull"
        )


def test_compilation_loudness_pass_one_measures_the_joined_audio() -> None:
    arguments = build_compilation_loudness_arguments(
        part_paths=[Path("card.mkv"), Path("ep1.mp4")], measure_filter="loudnorm=print_format=json"
    )
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "[v" not in graph
    assert graph.endswith("[a0][a1]concat=n=2:v=0:a=1,loudnorm=print_format=json[a]")
    assert arguments[arguments.index("-loglevel") + 1] == "info"
    assert arguments[-3:] == ["-f", "null", "-"]


def test_zip_names() -> None:
    assert zip_entry_stem(3, "Quzu və canavar") == "03 - Quzu-və-canavar"
    assert zip_entry_stem(7, 'Bad/"name"\r\n', width=3) == "007 - Bad-name"
    assert zip_entry_stem(1, "///") == "01 - episode"
    assert zip_file_name("Qara quzu") == "Qara-quzu-episodes.zip"


def test_download_file_name_keeps_its_rules_after_the_stem_split() -> None:
    assert safe_file_stem("  My trip! ") == "My-trip!"
    assert download_file_name("", 2) == "video-v2.mp4"


def test_expired_zips_are_deleted_by_age(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    series_id = uuid.uuid4()
    old = storage.resolve(export_zip_path(series_id, uuid.uuid4()))
    new = storage.resolve(export_zip_path(series_id, uuid.uuid4()))
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    now = time.time()
    os.utime(old, (now - 25 * 3600, now - 25 * 3600))

    assert delete_expired_exports(storage, max_age_hours=24, now=now) == 1
    assert not old.exists() and new.exists()
