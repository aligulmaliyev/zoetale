"""Voice samples: hearing a prebuilt voice before choosing it."""

from dataclasses import replace

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voice_sample_service import SAMPLE_TEXTS, sample_language
from app.workers.handlers import JobContext, handle_sample_voice
from tests.fakes.providers import ToneTtsProvider, fake_tts_providers
from tests.integration.series_support import body_of, run_job


async def test_a_voice_sample_is_made_once_and_then_served(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    queued = body_of(
        await api_client.post("/voice-samples", json={"voice_name": "Kore", "language": "az-AZ"}),
        202,
    )
    job = queued["job"]
    assert queued["sample_url"] is None
    assert job["job_type"] == "sample_voice"
    assert job["project_id"] is None and job["series_id"] is None
    # Asking again while it is queued gives the same job, never a second one.
    again = body_of(
        await api_client.post("/voice-samples", json={"voice_name": "Kore", "language": "az"}),
        202,
    )
    assert again["job"]["id"] == job["id"]

    finished = await run_job(db_session, job["id"], handle_sample_voice, job_context)
    assert finished.payload["text"] == SAMPLE_TEXTS["az"]
    assert finished.result is not None
    url = finished.result["sample_url"]
    assert url.startswith("/voice-samples/Kore/file?language=az&v=")

    stored = body_of(
        await api_client.post("/voice-samples", json={"voice_name": "Kore", "language": "az-AZ"})
    )
    assert stored == {"voice_name": "Kore", "sample_url": url, "job": None}
    audio = await api_client.get(url)
    assert audio.status_code == 200
    assert audio.headers["content-type"] == "audio/mpeg"
    assert len(audio.content) > 0

    voices = body_of(await api_client.get("/voices", params={"language": "az-AZ"}))["voices"]
    by_name = {voice["short_name"]: voice for voice in voices}
    assert by_name["Kore"]["sample_url"] == url
    assert by_name["Puck"]["sample_url"] is None
    # Another language has its own sample.
    english = body_of(await api_client.get("/voices", params={"language": "en-US"}))["voices"]
    assert all(voice["sample_url"] is None for voice in english)


async def test_a_sample_already_stored_is_not_spoken_again(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    tone = ToneTtsProvider()
    context = replace(job_context, tts_providers=fake_tts_providers(tone))
    first = body_of(
        await api_client.post("/voice-samples", json={"voice_name": "Puck", "language": "en"}), 202
    )
    await run_job(db_session, first["job"]["id"], handle_sample_voice, context)
    # A rerun (a crash after the file was written) finds it and makes no second call.
    rerun = await run_job(db_session, first["job"]["id"], handle_sample_voice, context)

    assert len(tone.calls) == 1
    assert rerun.result is not None and "Puck" in rerun.result["sample_url"]


async def test_only_prebuilt_voices_have_samples(api_client: AsyncClient) -> None:
    designed = await api_client.post(
        "/voice-samples", json={"voice_name": "voice_abc123", "language": "en"}
    )
    assert designed.status_code == 422
    unknown = await api_client.post(
        "/voice-samples", json={"voice_name": "Nobody", "language": "en"}
    )
    assert unknown.status_code == 422
    missing = await api_client.get("/voice-samples/Kore/file", params={"language": "en"})
    assert missing.status_code == 404


def test_a_language_without_a_sample_sentence_hears_english() -> None:
    assert sample_language("az-AZ") == "az"
    assert sample_language("tr") == "tr"
    assert sample_language("de-DE") == "en"
