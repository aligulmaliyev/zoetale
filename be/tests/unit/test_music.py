"""Background music (M20), the pure parts: audio type detection, the generation prompt,
loop and card lengths, the ffmpeg arguments, prices, and the Lyria provider against the
Gemini HTTP stub (no real call)."""

import base64
import itertools
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import DEFAULT_GEMINI_PRICES
from app.db.enums import CostKind, MusicRole
from app.errors import ProviderPermanentError, ProviderTransientError
from app.media.ffmpeg import (
    build_concat_loudness_arguments,
    build_final_render_arguments,
    build_placeholder_music_arguments,
)
from app.media.music import (
    MusicBed,
    MusicCard,
    MusicMix,
    MusicPlan,
    build_music_bed_arguments,
    card_duration_ms,
    effective_crossfade_ms,
    loop_count,
)
from app.media.title_cards import build_title_card_arguments, wrap_card_text
from app.providers.gemini_music import GeminiMusicProvider
from app.providers.placeholder_music import chord_for
from app.providers.usage import Usage, collect_usage
from app.services.music_service import INSTRUMENTAL_INSTRUCTION, build_music_prompt
from app.services.spending import CostEstimator, request_cost, usage_cost
from app.storage.local import detect_audio_mime_type, music_track_path
from tests.factories import make_series
from tests.fakes.gemini_http import GeminiHttpStub, audio_interaction, error_response


@pytest.mark.parametrize(
    ("data", "mime_type"),
    [
        (b"ID3\x04\x00rest", "audio/mpeg"),
        (b"\xff\xfb\x90\x64rest", "audio/mpeg"),
        (b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav"),
        (b"\x00\x00\x00\x20ftypM4A \x00\x00", "audio/mp4"),
        (b"\x00\x00\x00\x20ftypisom\x00\x00", "audio/mp4"),
        (b"\x89PNG\r\n\x1a\nrest", None),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", None),
        (b"", None),
        (b"plain text", None),
    ],
)
def test_audio_types_are_detected_from_the_content(data: bytes, mime_type: str | None) -> None:
    assert detect_audio_mime_type(data) == mime_type


def test_track_files_live_in_the_series_music_folder() -> None:
    series_id, track_id = uuid.uuid4(), uuid.uuid4()
    assert music_track_path(series_id, track_id, "audio/mp4") == (
        f"series/{series_id}/music/{track_id}.m4a"
    )


def test_the_generation_prompt_is_always_instrumental() -> None:
    series = make_series()
    series.tone = "warm, funny"

    prompt = build_music_prompt(MusicRole.bed, "  soft ukulele  ", series)

    assert prompt.splitlines() == [
        "Calm background music under dialogue, even and unobtrusive, that loops well.",
        "soft ukulele",
        "Mood: warm, funny.",
        INSTRUMENTAL_INSTRUCTION,
    ]
    assert INSTRUMENTAL_INSTRUCTION == (
        "Instrumental only: no vocals, no singing, no lyrics, no spoken words."
    )


@pytest.mark.parametrize(
    ("track_ms", "total_ms", "crossfade_ms", "copies"),
    [
        (30000, 20000, 2000, 1),
        (30000, 30000, 2000, 1),
        (30000, 30001, 2000, 2),
        (30000, 58000, 2000, 2),  # 30 + 28
        (30000, 58001, 2000, 3),
        (30000, 600000, 2000, 22),
    ],
)
def test_loop_count(track_ms: int, total_ms: int, crossfade_ms: int, copies: int) -> None:
    assert loop_count(track_ms, total_ms, crossfade_ms) == copies


def test_a_short_track_gets_a_shorter_crossfade() -> None:
    assert effective_crossfade_ms(30000, 2000) == 2000
    assert effective_crossfade_ms(3000, 2000) == 1500
    assert effective_crossfade_ms(10, 2000) == 10


def test_intro_and_outro_last_their_track_at_most_the_limit_in_whole_frames() -> None:
    assert card_duration_ms(30000, 15) == 15000
    assert card_duration_ms(8000, 15) == 8000
    assert card_duration_ms(1234, 15) == 1233  # 37 frames at 30 fps


def test_the_bed_loops_with_crossfaded_seams_fades_and_ducks() -> None:
    arguments = build_music_bed_arguments(
        track_path=Path("/m/bed.mp3"),
        track_duration_ms=30000,
        total_ms=70000,
        mix=MusicMix(fade_ms=1500, loop_crossfade_ms=2000),
        volume_expression="pow(10,-20/20)",
        output_path=Path("/t/bed.wav"),
    )

    assert [arguments[i + 1] for i, item in enumerate(arguments) if item == "-i"] == [
        "/m/bed.mp3"
    ] * 3
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "[t0][t1]acrossfade=d=2.000:c1=tri:c2=tri[l1]" in graph
    assert "[l1][t2]acrossfade=d=2.000:c1=tri:c2=tri[l2]" in graph
    assert "[l2]apad=whole_dur=70.000,atrim=end=70.000" in graph
    assert "afade=t=in:st=0:d=1.500,afade=t=out:st=68.500:d=1.500" in graph
    assert "volume='pow(10,-20/20)':eval=frame" in graph
    assert arguments[-2:] == ["pcm_s16le", "/t/bed.wav"]


def test_a_music_card_plays_its_track_cut_and_faded() -> None:
    arguments = build_title_card_arguments(
        width_px=1280,
        height_px=720,
        duration_seconds=15,
        output_path=Path("intro.mkv"),
        background_path=None,
        text_file_names=["line-0.txt"],
        music_path=Path("/m/intro.mp3"),
        fade_out_ms=1500,
    )

    assert "/m/intro.mp3" in arguments and "anullsrc=r=48000:cl=stereo" not in arguments
    graph = arguments[arguments.index("-filter_complex") + 1]
    assert "[1:a:0]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo" in graph
    assert "atrim=end=15,asetpts=N/SR/TB,afade=t=out:st=13.500:d=1.500,apad=whole_dur=15[a]" in (
        graph
    )
    assert arguments[arguments.index("-t") + 1] == "15"


def test_card_text_wraps() -> None:
    assert wrap_card_text("  Qara   quzu  ") == ["Qara quzu"]


def test_the_final_render_mixes_the_bed_after_the_intro() -> None:
    arguments = build_final_render_arguments(
        concat_list_path=Path("/t/clips.txt"),
        output_path=Path("/t/out.mp4"),
        audio_filter="loudnorm=I=-16",
        bed_path=Path("/t/bed.wav"),
        bed_delay_ms=4000,
    )

    graph = arguments[arguments.index("-filter_complex") + 1]
    assert graph == (
        "[1:a:0]adelay=4000|4000,apad[bed];"
        "[0:a:0][bed]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16[a]"
    )
    assert ("-map", "0:v:0") in set(itertools.pairwise(arguments))
    assert ("-map", "[a]") in set(itertools.pairwise(arguments))
    assert "-af" not in arguments
    measure = build_concat_loudness_arguments(
        concat_list_path=Path("/t/clips.txt"),
        measure_filter="loudnorm=print_format=json",
        bed_path=Path("/t/bed.wav"),
        bed_delay_ms=4000,
    )
    assert "/t/bed.wav" in measure and measure[-3:] == ["-f", "null", "-"]


def test_the_plan_records_the_tracks_it_plays() -> None:
    plan = MusicPlan(
        intro=MusicCard(track_id="i", path="i.mp3", duration_ms=15000, lines=("Show",)),
        bed=MusicBed(track_id="b", path="b.mp3", track_duration_ms=30000),
    )
    assert plan.snapshot == [{"role": "intro", "id": "i"}, {"role": "bed", "id": "b"}]
    assert plan.intro_ms == 15000
    assert MusicPlan().snapshot == [] and MusicPlan().intro_ms == 0


def test_the_placeholder_music_is_a_deterministic_chord() -> None:
    assert chord_for("calm piano") == chord_for("calm piano")
    arguments = build_placeholder_music_arguments(
        frequencies_hz=(220.0, 277.18), duration_seconds=30
    )
    assert arguments.count("-i") == 2 and "sine=frequency=220:duration=30" in arguments
    assert arguments[-3:] == ["-f", "mp3", "pipe:1"]
    with pytest.raises(ValueError):
        build_placeholder_music_arguments(frequencies_hz=(), duration_seconds=30)


def test_music_is_priced_per_generation() -> None:
    usage = Usage(kind=CostKind.music, provider="gemini", model="lyria-3-clip-preview")
    assert usage_cost(usage, DEFAULT_GEMINI_PRICES) == Decimal("0.0400")
    assert request_cost("lyria-3.5", DEFAULT_GEMINI_PRICES) == Decimal("0.0800")
    assert request_cost("unknown-model", DEFAULT_GEMINI_PRICES) == Decimal(0)
    estimator = CostEstimator.free()
    assert estimator.music() == 0
    priced = CostEstimator(
        text_model=None,
        image_model=None,
        image_size="1K",
        tts_model=None,
        gemini_prices=DEFAULT_GEMINI_PRICES,
        video_pricing=estimator.video_pricing,
        music_model="lyria-3-clip-preview",
    )
    assert priced.music() == Decimal("0.0400")


def _lyria(stub: GeminiHttpStub, max_attempts: int = 3) -> GeminiMusicProvider:
    return GeminiMusicProvider(
        client=stub.client(),
        model="lyria-3-clip-preview",
        timeout_seconds=5,
        max_attempts=max_attempts,
        retry_base_delay_seconds=0,
    )


async def test_lyria_sends_the_prompt_without_storage_and_reports_one_generation() -> None:
    mp3 = b"ID3\x04fake-mp3"
    stub = GeminiHttpStub(audio_interaction(base64.b64encode(mp3).decode(), "audio/mpeg"))

    with collect_usage() as usages:
        music = await _lyria(stub).generate(prompt="Calm. Instrumental only.")

    assert (music.data, music.mime_type, music.model) == (
        mp3,
        "audio/mpeg",
        "lyria-3-clip-preview",
    )
    body = stub.request_bodies[0]
    assert body["model"] == "lyria-3-clip-preview"
    assert body["input"] == "Calm. Instrumental only."
    assert body["store"] is False
    assert "response_format" not in body  # MP3, the default
    (usage,) = usages
    assert (usage.kind, usage.model) == (CostKind.music, "lyria-3-clip-preview")


async def test_lyria_is_not_retried_after_a_server_error() -> None:
    stub = GeminiHttpStub(error_response(500), error_response(500))

    with pytest.raises(ProviderTransientError):
        await _lyria(stub).generate(prompt="x")

    assert len(stub.request_bodies) == 1


async def test_lyria_is_retried_on_a_rate_limit() -> None:
    mp3 = base64.b64encode(b"ID3fake").decode()
    stub = GeminiHttpStub(error_response(429), audio_interaction(mp3, "audio/mpeg"))

    music = await _lyria(stub).generate(prompt="x")

    assert music.data == b"ID3fake" and len(stub.request_bodies) == 2


async def test_lyria_without_audio_fails() -> None:
    stub = GeminiHttpStub(audio_interaction("", "audio/mpeg"))

    with pytest.raises(ProviderPermanentError, match="no audio"):
        await _lyria(stub).generate(prompt="x")
