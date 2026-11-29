import base64
import io
import math
import struct
import wave
from pathlib import Path

import pytest

from app.errors import ProviderPermanentError, ProviderTransientError
from app.media.ffmpeg import FFPROBE_BINARY, run_media_tool
from app.media.probe import build_duration_arguments, parse_duration_ms, probe_duration_ms
from app.media.subtitles import parse_srt
from app.providers.gemini_tts import (
    GeminiTtsProvider,
    build_tts_request,
    pcm_to_wav,
    wav_duration_ms,
)
from app.providers.gemini_voices import is_gemini_voice_id, prebuilt_voices
from tests.fakes.gemini_http import (
    GeminiHttpStub,
    audio_interaction,
    error_response,
    text_interaction,
)

_SAMPLE_RATE_HZ = 24_000


def _silent_pcm(duration_ms: int) -> bytes:
    return b"\x00\x00" * (_SAMPLE_RATE_HZ * duration_ms // 1000)


def _wav_base64(duration_ms: int) -> str:
    wav = pcm_to_wav(_silent_pcm(duration_ms), sample_rate_hz=_SAMPLE_RATE_HZ)
    return base64.b64encode(wav).decode("ascii")


def _tone_pcm(duration_ms: int) -> bytes:
    """A swelling tone, closer to speech than silence: a VBR MP3 of it has no constant
    bitrate, so a length guessed from its first frame is far off."""
    count = _SAMPLE_RATE_HZ * duration_ms // 1000
    return b"".join(
        struct.pack(
            "<h",
            round(
                12_000
                * (index / count)
                * math.sin(2 * math.pi * (180 + 400 * index / count) * index / _SAMPLE_RATE_HZ)
            ),
        )
        for index in range(count)
    )


async def _header_duration_ms(path: Path) -> int:
    """ffprobe's container length: read from the MP3's Xing/Info header when it has one,
    otherwise guessed from the first frame's bitrate."""
    output = await run_media_tool(
        FFPROBE_BINARY, build_duration_arguments(path), timeout_seconds=30
    )
    return parse_duration_ms(output.decode())


def _provider(stub: GeminiHttpStub, max_attempts: int = 3) -> GeminiTtsProvider:
    return GeminiTtsProvider(
        client=stub.client(),
        model="tts-model",
        timeout_seconds=5,
        max_attempts=max_attempts,
        retry_base_delay_seconds=0,
    )


async def test_returns_mp3_and_sentence_subtitles_spanning_the_audio(tmp_path: Path) -> None:
    stub = GeminiHttpStub(audio_interaction(_wav_base64(2000)))

    audio = await _provider(stub).synthesize(text="Hello there. How are you?", voice="Kore")

    mp3_path = tmp_path / "out.mp3"
    mp3_path.write_bytes(audio.audio_mp3)
    assert abs(await probe_duration_ms(mp3_path) - 2000) < 100
    cues = parse_srt(audio.subtitles_srt)
    assert [cue.text for cue in cues] == ["Hello there.", "How are you?"]
    assert cues[0].start_ms == 0
    assert cues[-1].end_ms == 2000


async def test_mp3_carries_its_length_header_and_the_wav_duration(tmp_path: Path) -> None:
    # The Bulaq bug: an MP3 encoded to a pipe had no length header and probed 2.4 s short.
    wav = pcm_to_wav(_tone_pcm(7713), sample_rate_hz=_SAMPLE_RATE_HZ)
    stub = GeminiHttpStub(audio_interaction(base64.b64encode(wav).decode("ascii")))

    audio = await _provider(stub).synthesize(text="One. Two.", voice="Kore")

    assert audio.duration_ms == 7713
    mp3_path = tmp_path / "speech.mp3"
    mp3_path.write_bytes(audio.audio_mp3)
    assert abs(await _header_duration_ms(mp3_path) - 7713) <= 30
    assert abs(await probe_duration_ms(mp3_path) - 7713) <= 30


async def test_request_sends_voice_style_and_audio_format_without_storage() -> None:
    stub = GeminiHttpStub(audio_interaction(_wav_base64(200)))

    await _provider(stub).synthesize(text="Hi.", voice="voice_abc123", style="calm narrator")

    body = stub.request_bodies[0]
    assert body["model"] == "tts-model"
    assert body["store"] is False
    assert body["response_format"] == {"type": "audio"}
    assert body["generation_config"] == {"speech_config": [{"voice": "voice_abc123"}]}
    [step] = body["input"]
    assert step["type"] == "user_input"
    assert step["content"] == [
        {
            "type": "text",
            "text": "Hi.",
            "annotations": [{"type": "speech_metadata", "style": "calm narrator"}],
        }
    ]


@pytest.mark.parametrize("style", [None, "", "   "])
def test_request_without_style_has_no_annotations(style: str | None) -> None:
    request = build_tts_request(model="tts-model", text="Hi.", voice="Kore", style=style)

    assert request["input"][0]["content"] == [{"type": "text", "text": "Hi."}]


async def test_text_instead_of_audio_is_retried() -> None:
    stub = GeminiHttpStub(
        text_interaction("Sure! Here is the audio."), audio_interaction(_wav_base64(200))
    )

    audio = await _provider(stub).synthesize(text="Hi.", voice="Kore")

    assert audio.audio_mp3
    assert len(stub.request_bodies) == 2


async def test_text_instead_of_audio_every_time_is_transient() -> None:
    stub = GeminiHttpStub(text_interaction("one"), text_interaction("two"))

    with pytest.raises(ProviderTransientError, match="text instead of audio"):
        await _provider(stub, max_attempts=2).synthesize(text="Hi.", voice="Kore")


async def test_server_error_is_retried() -> None:
    stub = GeminiHttpStub(error_response(500), audio_interaction(_wav_base64(200)))

    await _provider(stub).synthesize(text="Hi.", voice="Kore")

    assert len(stub.request_bodies) == 2


async def test_bad_request_is_permanent_and_not_retried() -> None:
    stub = GeminiHttpStub(error_response(400, "Unknown voice"))

    with pytest.raises(ProviderPermanentError, match="400"):
        await _provider(stub).synthesize(text="Hi.", voice="Nobody")

    assert len(stub.request_bodies) == 1


async def test_zero_quota_is_permanent() -> None:
    stub = GeminiHttpStub(error_response(429, "Quota exceeded, limit: 0 (Free Tier)"))

    with pytest.raises(ProviderPermanentError, match="enable billing"):
        await _provider(stub).synthesize(text="Hi.", voice="Kore")


async def test_invalid_audio_data_is_permanent() -> None:
    stub = GeminiHttpStub(audio_interaction("not base64!"))

    with pytest.raises(ProviderPermanentError, match="invalid audio"):
        await _provider(stub).synthesize(text="Hi.", voice="Kore")


async def test_unreadable_wav_is_permanent() -> None:
    stub = GeminiHttpStub(audio_interaction(base64.b64encode(b"not a wav").decode("ascii")))

    with pytest.raises(ProviderPermanentError, match="unreadable audio"):
        await _provider(stub).synthesize(text="Hi.", voice="Kore")


async def test_headerless_pcm_is_wrapped_as_wav(tmp_path: Path) -> None:
    pcm_base64 = base64.b64encode(_silent_pcm(500)).decode("ascii")
    stub = GeminiHttpStub(audio_interaction(pcm_base64, mime_type="audio/L16;rate=24000"))

    audio = await _provider(stub).synthesize(text="Hi.", voice="Kore")

    mp3_path = tmp_path / "out.mp3"
    mp3_path.write_bytes(audio.audio_mp3)
    assert abs(await probe_duration_ms(mp3_path) - 500) < 100


def test_missing_model_is_permanent() -> None:
    with pytest.raises(ProviderPermanentError, match="GEMINI_TTS_MODEL"):
        GeminiTtsProvider(
            client=GeminiHttpStub().client(), model="", timeout_seconds=5, max_attempts=1
        )


def test_wav_duration_ms_reads_the_header() -> None:
    wav = pcm_to_wav(_silent_pcm(1500), sample_rate_hz=_SAMPLE_RATE_HZ)

    assert wav_duration_ms(wav) == 1500
    with wave.open(io.BytesIO(wav), "rb") as reader:
        assert (reader.getnchannels(), reader.getsampwidth()) == (1, 2)


@pytest.mark.parametrize(
    ("voice", "is_valid"),
    [
        ("Kore", True),
        ("Sulafat", True),
        ("voice_abc123XYZ", True),
        ("voicekey_x-y_z", True),
        ("kore", False),
        ("en-US-AriaNeural", False),
        ("voice_", False),
        ("", False),
    ],
)
def test_is_gemini_voice_id(voice: str, is_valid: bool) -> None:
    assert is_gemini_voice_id(voice) is is_valid


def test_prebuilt_voices_are_multilingual_with_descriptions() -> None:
    voices = prebuilt_voices("az-AZ")

    assert len(voices) == 30
    kore = next(voice for voice in voices if voice.short_name == "Kore")
    assert kore.locale == "az-AZ"
    assert kore.description == "Firm"
    assert kore.friendly_name == "Kore (Firm)"
    assert kore.gender is None
    assert [voice.short_name for voice in voices] == sorted(voice.short_name for voice in voices)
