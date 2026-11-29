"""M37 E: one speech pace for both providers: a sentence in Gemini's style, ElevenLabs'
speech time-stretched with its word times scaled."""

from pathlib import Path

from app.db.enums import SpeechPace, TtsProviderName
from app.media.probe import probe_duration_ms
from app.media.speech_pace import (
    PACE_SENTENCES,
    build_atempo_arguments,
    scale_words,
    split_pace,
    with_pace,
)
from app.media.subtitles import TimedWord
from app.providers.placeholder_tts import PlaceholderElevenLabsTtsProvider
from app.services.voiceover_service import speak


def test_normal_adds_nothing_and_the_others_a_sentence() -> None:
    assert with_pace("warm", SpeechPace.normal) == "warm"
    assert with_pace("", SpeechPace.slow) == PACE_SENTENCES[SpeechPace.slow]
    assert with_pace("warm", SpeechPace.fast) == f"warm; {PACE_SENTENCES[SpeechPace.fast]}"


def test_elevenlabs_gets_the_style_back_without_the_sentence() -> None:
    assert split_pace(with_pace("warm", SpeechPace.slow)) == ("warm", SpeechPace.slow)
    assert split_pace(with_pace("", SpeechPace.fast)) == (None, SpeechPace.fast)
    assert split_pace("warm") == ("warm", SpeechPace.normal)
    assert split_pace(None) == (None, SpeechPace.normal)


def test_slower_speech_has_later_words() -> None:
    words = (TimedWord(text="Kama", start_ms=0, end_ms=450), TimedWord("oyandı", 450, 900))
    assert scale_words(words, 0.9) == (
        TimedWord(text="Kama", start_ms=0, end_ms=500),
        TimedWord(text="oyandı", start_ms=500, end_ms=1000),
    )
    assert "atempo=0.9" in build_atempo_arguments(0.9)


async def test_elevenlabs_speech_is_stretched_to_the_pace(tmp_path: Path) -> None:
    """The ElevenLabs stand-in at a slow pace: the style it gets has no pace sentence, and
    the speech is about 1 / 0.9 as long, its word times scaled."""
    provider = PlaceholderElevenLabsTtsProvider(chars_per_second=14, min_ms=1000)
    text = "Kama oyandı və pəncərəyə baxdı."
    normal = await speak(
        provider,
        text=text,
        voice="TestVoiceAyla0000001",
        style=None,
        pronunciations=(),
        provider_name=TtsProviderName.elevenlabs,
    )
    slow = await speak(
        provider,
        text=text,
        voice="TestVoiceAyla0000001",
        style=with_pace("warm", SpeechPace.slow),
        pronunciations=(),
        provider_name=TtsProviderName.elevenlabs,
    )
    lengths = []
    for name, audio in (("normal", normal), ("slow", slow)):
        path = tmp_path / f"{name}.mp3"
        path.write_bytes(audio.audio_mp3)
        lengths.append(await probe_duration_ms(path))
    assert abs(lengths[1] - lengths[0] / 0.9) < 120
    assert normal.words is not None and slow.words is not None
    assert slow.words[-1].end_ms == round(normal.words[-1].end_ms / 0.9)
