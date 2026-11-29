"""ElevenLabs TTS against an HTTP stub (M28): speaking is paid work, so it is retried only
when rate limited or when nothing reached ElevenLabs; the key goes only in its header; the
alignment gives an exact SRT and word times."""

from decimal import Decimal

import httpx
import pytest

from app.db.enums import CostKind
from app.errors import ProviderPermanentError, ProviderTransientError
from app.media.subtitles import parse_srt
from app.providers.usage import collect_usage
from tests.fakes.elevenlabs_http import (
    TEST_ELEVENLABS_KEY,
    TEST_MODEL,
    TEST_VOICE_ID,
    ElevenLabsHttpStub,
    alignment,
    http_status,
    raise_error,
    speech,
    voices_page,
)

TEXT = "Hello there. How are you?"
NEXT_PAGE = "page-2"


@pytest.mark.parametrize(
    "reply", [raise_error(httpx.ReadTimeout), http_status(500), http_status(503)]
)
async def test_speaking_is_never_retried_once_it_may_have_reached_elevenlabs(
    reply: httpx.Response,
) -> None:
    stub = ElevenLabsHttpStub(reply, speech(aligned=alignment(TEXT)))

    with pytest.raises(ProviderTransientError) as raised:
        await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID)

    assert len(stub.requests) == 1
    assert TEST_ELEVENLABS_KEY not in raised.value.message


@pytest.mark.parametrize("reply", [http_status(429), raise_error(httpx.ConnectError)])
async def test_speaking_is_retried_when_rate_limited_or_nothing_was_sent(
    reply: httpx.Response,
) -> None:
    stub = ElevenLabsHttpStub(reply, speech(aligned=alignment(TEXT)))

    audio = await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID)

    assert audio.audio_mp3 == b"ID3fake-mp3"
    assert len(stub.requests) == 2


async def test_a_rejected_request_is_permanent_and_never_quotes_the_key() -> None:
    stub = ElevenLabsHttpStub(
        http_status(422, f'{{"detail": [{{"msg": "bad voice for key {TEST_ELEVENLABS_KEY}"}}]}}')
    )

    with pytest.raises(ProviderPermanentError) as raised:
        await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID)

    assert len(stub.requests) == 1
    assert "bad voice" in raised.value.message
    assert TEST_ELEVENLABS_KEY not in raised.value.message


async def test_the_key_goes_only_in_its_header_and_the_cost_is_the_characters_sent() -> None:
    sent_text = "[whispers] " + TEXT
    stub = ElevenLabsHttpStub(speech(aligned=alignment(sent_text)))

    with collect_usage() as usages:
        await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID, style="whispering")

    (request,) = stub.requests
    assert request.method == "POST"
    assert request.path == f"/v1/text-to-speech/{TEST_VOICE_ID}/with-timestamps"
    assert request.params == {"output_format": "mp3_44100_128"}
    assert request.body == {"text": sent_text, "model_id": TEST_MODEL}
    assert request.headers["xi-api-key"] == TEST_ELEVENLABS_KEY
    assert TEST_ELEVENLABS_KEY not in request.url + str(request.body)
    (usage,) = usages
    assert usage.kind is CostKind.tts
    assert usage.provider == "elevenlabs"
    assert usage.units == {"characters": len(sent_text)}
    assert usage.cost_usd == Decimal(len(sent_text)) * Decimal("0.08") / 1000


async def test_the_alignment_gives_exact_sentences_and_words_without_the_tags() -> None:
    sent_text = "[excited] " + TEXT
    stub = ElevenLabsHttpStub(speech(aligned=alignment(sent_text, seconds_per_character=0.1)))

    audio = await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID, style="excited")

    assert audio.words is not None
    assert [word.text for word in audio.words] == TEXT.split()
    hello = audio.words[0]
    # "[excited] " is 10 characters: "Hello" starts at 1.0 s and ends at 1.5 s.
    assert (hello.start_ms, hello.end_ms) == (1000, 1500)
    first, second = parse_srt(audio.subtitles_srt)
    assert first.text == "Hello there."
    assert (first.start_ms, first.end_ms) == (1000, second.start_ms)
    assert second.text == "How are you?"
    assert second.end_ms == audio.words[-1].end_ms


async def test_an_alignment_that_does_not_match_falls_back_to_proportional_times() -> None:
    stub = ElevenLabsHttpStub(speech(aligned=alignment("Something else entirely.")))

    audio = await stub.provider().synthesize(text=TEXT, voice=TEST_VOICE_ID)

    assert audio.words is None
    cues = parse_srt(audio.subtitles_srt)
    assert [cue.text for cue in cues] == ["Hello there.", "How are you?"]
    # The speech ends where the alignment ends (24 characters x 50 ms).
    assert cues[-1].end_ms == 1200


async def test_voices_are_listed_page_by_page_and_free_listing_is_retried() -> None:
    first = {
        "voice_id": "AAAAAAAAAAAAAAAAAAAA",
        "name": "Zed",
        "labels": {"gender": "male", "accent": "american"},
        "preview_url": "https://example.test/zed.mp3",
        "verified_languages": [],
    }
    second = {
        "voice_id": "BBBBBBBBBBBBBBBBBBBB",
        "name": "Ayla",
        "labels": {"gender": "female"},
        "verified_languages": [
            {"language": "az", "locale": "az-AZ", "preview_url": "https://example.test/ayla.mp3"}
        ],
    }
    stub = ElevenLabsHttpStub(
        http_status(500),
        voices_page([first, {"voice_id": "not-a-voice"}], next_page_token=NEXT_PAGE),
        voices_page([second]),
    )

    voices = await stub.provider().list_voices(language="az-AZ")

    assert [voice.short_name for voice in voices] == [second["voice_id"], first["voice_id"]]
    assert voices[0].preview_url == "https://example.test/ayla.mp3"
    assert voices[0].gender == "female"
    assert stub.requests[-1].params["next_page_token"] == NEXT_PAGE
    assert all(request.headers["xi-api-key"] == TEST_ELEVENLABS_KEY for request in stub.requests)
