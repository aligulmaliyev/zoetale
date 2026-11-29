from pathlib import Path

import pytest

from app.media.ffmpeg import FFPROBE_BINARY, run_media_tool
from app.media.probe import build_duration_arguments, parse_duration_ms, probe_duration_ms
from app.providers.gemini_voices import PREBUILT_VOICES
from app.providers.placeholder_tts import PlaceholderTtsProvider, placeholder_duration_ms


@pytest.mark.parametrize(
    ("text", "expected_ms"),
    [
        ("", 1000),
        ("Hi.", 1000),
        ("x" * 28, 2000),
        ("a b c d e f g h i j k l m n", 1000),
        ("Salam, dünya! Bu gün hava çox gözəldir.", 2357),
    ],
)
def test_duration_counts_non_space_characters_with_a_minimum(text: str, expected_ms: int) -> None:
    assert placeholder_duration_ms(text, chars_per_second=14, min_ms=1000) == expected_ms


async def test_synthesize_makes_silent_mp3_of_that_length_with_sentence_subtitles(
    tmp_path: Path,
) -> None:
    provider = PlaceholderTtsProvider(chars_per_second=14, min_ms=1000)
    text = "The volcano sleeps. Then it wakes up with a roar!"

    audio = await provider.synthesize(text=text, voice="Kore", style="calm")

    expected_ms = placeholder_duration_ms(text, chars_per_second=14, min_ms=1000)
    assert audio.duration_ms == expected_ms
    path = tmp_path / "speech.mp3"
    path.write_bytes(audio.audio_mp3)
    assert abs(await probe_duration_ms(path) - expected_ms) <= 30
    # Written to a file, so the length is in the MP3's header, not guessed.
    header = await run_media_tool(
        FFPROBE_BINARY, build_duration_arguments(path), timeout_seconds=30
    )
    assert abs(parse_duration_ms(header.decode()) - expected_ms) <= 30
    cues = audio.subtitles_srt.strip().split("\n\n")
    assert [cue.splitlines()[-1] for cue in cues] == [
        "The volcano sleeps.",
        "Then it wakes up with a roar!",
    ]


async def test_it_speaks_gemini_voices() -> None:
    provider = PlaceholderTtsProvider(chars_per_second=14, min_ms=1000)

    voices = await provider.list_voices(language="az-AZ")

    assert sorted(voice.short_name for voice in voices) == sorted(PREBUILT_VOICES)
    assert provider.is_valid_voice("Kore")
    assert provider.is_valid_voice("voice_abc123")
    assert not provider.is_valid_voice("en-US-AriaNeural")
