"""The plaintext Gemini key never leaves the server (M22); nor do the platform's RunPod,
object storage (M25), and ElevenLabs (M28 voices, M31b sound effects) secrets.

One user saves a key (and, along the way, a rejected and a malformed one: Google's fake
answer quotes the key back), then calls every API route with real data (the isolation
suite's world), reads first, then every change, deleting the account last. Meanwhile every
log record of the process is captured at DEBUG, our own and the libraries' (the Gemini SDK
and httpx included, through the real key check against the HTTP stub). Afterwards:
- no response body or header contains the key;
- no log line, as the JSON formatter writes it, contains it;
- no log record of our own code carries it, even before redaction;
- no row of any table contains it (job payloads, errors, costs, ...).
It runs twice: with a Google-shaped key, and with a key of another shape, which only the
exact-value redaction can catch.
"""

import dataclasses
import io
import json
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import httpx
import pytest
from google import genai
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.db.enums import (
    ContentStatus,
    JobStatus,
    JobType,
    ProjectStage,
    TtsProviderName,
    VideoProviderName,
)
from app.db.models.job import Job
from app.errors import ProviderError, ProviderPermanentError
from app.logging_config import JsonFormatter
from app.providers import gemini_text
from app.providers.elevenlabs_sfx import ElevenLabsSfxProvider
from app.providers.elevenlabs_tts import ElevenLabsTtsProvider
from app.providers.gemini_client import create_gemini_client
from app.providers.gemini_keys import GeminiKeyValidator
from app.providers.object_storage import S3ObjectStorage
from app.providers.runpod_client import RunPodClient
from app.providers.runpod_video import RunPodVideoProvider, wan_capabilities
from app.providers.usage import collect_usage
from app.services.job_service import fail_job
from app.services.script_service import scene_count_for_duration
from app.services.spending import record_usages
from app.services.state_machine import set_job_status
from app.services.video_pricing import VideoPricing
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.workers.handlers import HANDLERS, JobContext, bind_owner_key
from app.workers.video_handler import run_clip_job
from tests.accounts import (
    FakeKeyValidator,
    account_client,
    account_settings,
    csrf,
    save_key,
    sign_in,
)
from tests.factories import add_audio, add_image, add_scene, make_project
from tests.fakes.elevenlabs_http import alignment, http_status, sound, speech
from tests.fakes.gemini_http import error_response, text_interaction
from tests.fakes.providers import FakeVideoProvider, FakeVoiceDesigner, tiny_mp4
from tests.fakes.runpod_http import job_status, run_accepted
from tests.integration.test_clip_sound import _finish_clip as finish_clip
from tests.integration.test_isolation import (  # the isolation suite's world and call list
    NO_ID_OPERATIONS,
    _build_world,
    _calls,
    _send,
)
from tests.integration.test_runpod_clips import _sine_mp3 as sine_mp3
from tests.integration.test_runpod_clips import _write_images as write_scene_images

GOOGLE_SHAPED = "AIzaSyExposureTestKey-0123456789abcdefg"
OTHER_SHAPE = "gm-exposure-test-key-0123456789-abcdefgh"
EMAIL = "ada@example.com"
# The routes without an id: lists and pages of the signed-in user; changes need a body.
NO_ID_READS = sorted(path for (method, path), reason in NO_ID_OPERATIONS.items() if method == "GET")


@dataclass
class Captured:
    stream: io.StringIO = field(default_factory=io.StringIO)
    records: list[logging.LogRecord] = field(default_factory=list)


class _Recorder(logging.Handler):
    def __init__(self, captured: Captured) -> None:
        super().__init__(level=logging.DEBUG)
        self._captured = captured

    def emit(self, record: logging.LogRecord) -> None:
        self._captured.records.append(record)


@contextmanager
def capturing_logs() -> Iterator[Captured]:
    """Every log record of the process at DEBUG: formatted as the server writes them, and
    raw. Installed after the app is created (`configure_logging` replaces the root
    handlers)."""
    captured = Captured()
    formatted = logging.StreamHandler(captured.stream)
    formatted.setLevel(logging.DEBUG)
    formatted.setFormatter(JsonFormatter())
    recorder = _Recorder(captured)
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(formatted)
    root.addHandler(recorder)
    root.setLevel(logging.DEBUG)
    try:
        yield captured
    finally:
        root.removeHandler(formatted)
        root.removeHandler(recorder)
        root.setLevel(previous_level)


@pytest.fixture
def captured_logs() -> Iterator[Captured]:
    with capturing_logs() as captured:
        yield captured


def _gemini_echoing_the_key(key: str) -> GeminiKeyValidator:
    """The real key check (google-genai, httpx) against a stub that rejects the key and
    quotes it back, as a careless server might."""

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == key
        body = {"error": {"code": 400, "message": f"API key not valid: {key}"}}
        return httpx.Response(400, json=body)

    def client_for(api_key: SecretStr) -> genai.Client:
        transport = httpx.MockTransport(reply)
        return create_gemini_client(
            api_key, httpx_async_client=httpx.AsyncClient(transport=transport)
        )

    return GeminiKeyValidator(
        timeout_seconds=5, max_attempts=1, client_factory=client_for, retry_base_delay_seconds=0
    )


async def _all_rows_as_text(db_session: AsyncSession) -> str:
    rows: list[str] = []
    for table in Base.metadata.sorted_tables:
        result = await db_session.execute(
            text(f'SELECT row_to_json(t)::text FROM "{table.name}" t')  # noqa: S608
        )
        rows.extend(str(row[0]) for row in result)
    return "\n".join(rows)


def _assert_absent(key: str, haystack: str, where: str) -> None:
    assert key not in haystack, f"The key appears in {where}"
    # Neither the key without its last four characters (what the UI may show).
    assert key[:-4] not in haystack, f"Most of the key appears in {where}"


class Scan:
    """Every response the test received: request line, headers, and body."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.count = 0

    def keep(self, response: httpx.Response) -> httpx.Response:
        self.count += 1
        self.parts.append(f"{response.request.method} {response.request.url}")
        self.parts.append(json.dumps(dict(response.headers)))
        self.parts.append(response.text)
        return response


async def _exercise(
    api: httpx.AsyncClient,
    key: str,
    validator: FakeKeyValidator,
    db_session: AsyncSession,
    storage: LocalStorage,
    scan: Scan,
) -> int:
    """Everything a user can do with their key; returns how many responses to expect."""
    owner_id = uuid.UUID(str((await sign_in(api, EMAIL))["id"]))
    terms = scan.keep(await api.get("/account/gemini-terms")).json()
    scan.keep(
        await api.post(
            "/account/gemini-terms/acknowledge",
            json={"version": terms["version"]},
            headers=csrf(api),
        )
    )
    # M42: saving a key is 410 (a malformed one or an oversized body 422 first); none of
    # the answers may echo it.
    for attempt in (key + "x", f"{key} with spaces", key * 20):
        refused = scan.keep(
            await api.put("/account/api-key", json={"api_key": attempt}, headers=csrf(api))
        )
        assert refused.status_code in {410, 422}, refused.text
    gone = scan.keep(await api.put("/account/api-key", json={"api_key": key}, headers=csrf(api)))
    assert gone.status_code == 410, gone.text
    # A key saved before M42 (it can still be read as `last4` and removed).
    await save_key(api, key)
    assert validator.checked[-1] == key

    # The real SDK path with the key, against a stub that echoes it back.
    with pytest.raises(ProviderPermanentError) as rejected_by_google:
        await _gemini_echoing_the_key(key).validate(SecretStr(key))
    _assert_absent(key, str(rejected_by_google.value), "a provider error")

    world = await _build_world(db_session, storage, owner_id, "a")
    for path in NO_ID_READS:
        scan.keep(await api.get(path, params={"series_id": world.ids["series_id"]}))
    calls = _calls(world)
    assert len(calls) >= 90
    for call in [item for item in calls if item.method == "GET"]:
        scan.keep(await _send(api, call))
    for call in [item for item in calls if item.method != "GET"]:
        scan.keep(await _send(api, call))
    scan.keep(await api.get("http://test/openapi.json"))
    scan.keep(
        await api.request("DELETE", "/account", json={"confirm_email": EMAIL}, headers=csrf(api))
    )
    # Terms (2), three refused keys, the saved key, the id-less reads, every call with an
    # id, the OpenAPI document, and the account deletion.
    return 2 + 3 + 1 + len(NO_ID_READS) + len(calls) + 2


@pytest.mark.parametrize("key", [GOOGLE_SHAPED, OTHER_SHAPE], ids=["google-shaped", "other-shape"])
async def test_the_key_appears_in_no_response_log_line_or_row(
    key: str, db_session: AsyncSession, storage: LocalStorage
) -> None:
    validator = FakeKeyValidator(rejected={key + "x"})
    scan = Scan()
    client = account_client(
        db_session,
        account_settings(),
        validator=validator,
        designer=FakeVoiceDesigner(),
        storage=storage,
    )
    with capturing_logs() as logs:
        async with client as api:
            expected = await _exercise(api, key, validator, db_session, storage, scan)

    assert scan.count == expected
    _assert_absent(key, "\n".join(scan.parts), "an API response")
    libraries = {record.name.split(".")[0] for record in logs.records}
    assert {"app", "httpx"} <= libraries, libraries
    _assert_absent(key, logs.stream.getvalue(), "a log line")
    for record in logs.records:
        if record.name.startswith("app."):
            raw = f"{record.msg} {record.args} {record.exc_text or ''}"
            _assert_absent(key, raw, f"a raw log record of {record.name}")
    _assert_absent(key, await _all_rows_as_text(db_session), "a database row")


def test_the_scan_would_notice_a_leak(captured_logs: Captured) -> None:
    """The check above is not vacuous: a value logged raw by our code is in the record the
    scan reads."""
    leaked = f"gm-never-registered-{uuid.uuid4().hex}"
    logging.getLogger("app.leaky").info("calling Gemini with %s", leaked)

    record = captured_logs.records[-1]
    assert record.name == "app.leaky" and leaked in f"{record.msg} {record.args}"
    assert leaked in captured_logs.stream.getvalue()


def _script_json() -> str:
    scene = {"narration": "Otters hold hands.", "image_prompt": "Two otters floating."}
    return json.dumps({"title": "Otters", "scenes": [scene, scene, scene]})


def _outline_json(scene_count: int) -> str:
    return json.dumps(
        {
            "hook": "Why do otters hold hands?",
            "beats": ["They sleep on water.", "They drift apart."],
            "landing": "So they hold on.",
            "scenes": [f"Scene {number}." for number in range(1, scene_count + 1)],
        }
    )


@pytest.mark.parametrize("key", [GOOGLE_SHAPED, OTHER_SHAPE], ids=["google-shaped", "other-shape"])
async def test_a_job_paid_with_the_key_leaks_it_nowhere(
    key: str, db_session: AsyncSession, storage: LocalStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real Gemini text job with the platform's key (M42), against the HTTP stub: once it
    succeeds, once Google rejects it and quotes the key, and the failure is stored as the runner
    stores it. The full prompt is logged at DEBUG. M33: a script job writes its outline,
    the script, and the review; a rejected outline is logged and the script still tried."""
    rejection = error_response(400, f"API key not valid: {key}")
    replies = [
        text_interaction(_outline_json(scene_count_for_duration(30))),
        text_interaction(_script_json()),
        text_interaction(_script_json()),
        rejection,
        error_response(400, f"API key not valid: {key}"),
    ]
    sent_keys: list[str | None] = []

    def reply(request: httpx.Request) -> httpx.Response:
        sent_keys.append(request.headers.get("x-goog-api-key"))
        return replies.pop(0)

    def stub_client(api_key: SecretStr) -> genai.Client:
        return create_gemini_client(
            api_key, httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(reply))
        )

    monkeypatch.setattr(gemini_text, "create_gemini_client", stub_client)
    # M42: the platform's key pays for the job.
    settings = account_settings(
        text_provider="gemini", gemini_text_model="text-model", gemini_api_key=SecretStr(key)
    )
    scan = Scan()
    client = account_client(db_session, settings, storage=storage)
    with capturing_logs() as logs:
        async with client as api:
            await sign_in(api, EMAIL)
            context = dataclasses.replace(JobContext.from_settings(settings), storage=storage)
            for outcome in ("succeeds", "rejected"):
                created = await api.post("/projects", json=_project_body(), headers=csrf(api))
                project_id = created.json()["id"]
                queued = scan.keep(
                    await api.post(f"/projects/{project_id}/script/generate", headers=csrf(api))
                )
                job = await db_session.get(Job, uuid.UUID(queued.json()["id"]))
                assert job is not None
                bound = await bind_owner_key(db_session, job, context)
                try:
                    await HANDLERS[JobType.generate_script](db_session, job, bound)
                    assert outcome == "succeeds"
                    set_job_status(job, JobStatus.running)
                    set_job_status(job, JobStatus.succeeded)
                except ProviderPermanentError as error:
                    assert outcome == "rejected"
                    await db_session.rollback()
                    job = await db_session.get(Job, job.id)
                    assert job is not None
                    set_job_status(job, JobStatus.running)
                    await fail_job(db_session, job, error)
                await db_session.flush()
                scan.keep(await api.get(f"/jobs/{job.id}"))
                scan.keep(await api.get(f"/projects/{project_id}"))

    assert sent_keys == [key] * 5
    assert "Gemini script_system prompt" in logs.stream.getvalue()
    failed = scan.parts[-4]
    assert "Gemini HTTP 400" in failed and "API key not valid: [REDACTED]" in failed
    _assert_absent(key, "\n".join(scan.parts), "an API response")
    _assert_absent(key, logs.stream.getvalue(), "a log line")
    for record in logs.records:
        if record.name.startswith("app."):
            raw = f"{record.msg} {record.args} {record.exc_text or ''}"
            _assert_absent(key, raw, f"a raw log record of {record.name}")
    _assert_absent(key, await _all_rows_as_text(db_session), "a database row")


def _project_body() -> dict[str, object]:
    return {
        "title": "Otters",
        "topic": "Sea otters",
        "language": "en-US",
        "voice_name": "Kore",
        "aspect_ratio": "16:9",
        "style_prompt": "watercolour",
        "target_duration_seconds": 30,
    }


# --- M25: the platform's RunPod key and object storage secret ---------------------------------

RUNPOD_KEY = "rpa_EXPOSURE0123456789abcdefghijklmnopqrstuv"
R2_SECRET = "r2exposuresecret0123456789abcdef0123456789abcdef0123456789abcdef"  # noqa: S105
R2_ACCESS_KEY_ID = "r2exposureaccesskeyid0123456789"
WAN_ENDPOINT = "wan-endpoint"


@dataclass
class _Sent:
    method: str
    url: str
    headers: str
    body: str


def _recorded(request: httpx.Request, sent: list[_Sent]) -> None:
    sent.append(
        _Sent(
            request.method,
            str(request.url),
            json.dumps(dict(request.headers)),
            request.content.decode(errors="replace"),
        )
    )


def _echo(status_code: int) -> httpx.Response:
    """A careless server quoting both secrets back."""
    return httpx.Response(status_code, text=f"denied: key={RUNPOD_KEY} secret={R2_SECRET}")


async def test_the_runpod_key_and_object_storage_secret_leak_nowhere(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    """A Wan clip queued through the API and run against stubs of RunPod and R2 that quote
    both secrets back in their errors: the RunPod key is sent only in RunPod's
    Authorization header, the R2 secret is never sent anywhere (it only signs), and
    neither appears in a response, a log line, a raw log record of our code, or a row."""
    settings = account_settings(
        video_provider="runpod_wan",
        runpod_api_key=SecretStr(RUNPOD_KEY),
        runpod_endpoint_wan_i2v=WAN_ENDPOINT,
        object_storage_endpoint="https://account.r2.test",
        object_storage_bucket="media",
        object_storage_access_key_id=R2_ACCESS_KEY_ID,
        object_storage_secret_access_key=SecretStr(R2_SECRET),
    )
    to_runpod: list[_Sent] = []
    to_r2: list[_Sent] = []
    runpod_replies = [
        run_accepted("rp-1"),
        job_status(
            "FAILED",
            job_id="rp-1",
            delay_ms=900,
            execution_ms=4000,
            error=f"worker crashed: key={RUNPOD_KEY} secret={R2_SECRET}",
        ),
    ]

    def runpod_reply(request: httpx.Request) -> httpx.Response:
        _recorded(request, to_runpod)
        return runpod_replies.pop(0)

    def r2_reply(request: httpx.Request) -> httpx.Response:
        _recorded(request, to_r2)
        # Uploads work; the clean-up after the failure is refused, quoting the secrets.
        return httpx.Response(200) if request.method == "PUT" else _echo(500)

    bucket = S3ObjectStorage(
        endpoint=settings.object_storage_endpoint,
        bucket=settings.object_storage_bucket,
        access_key_id=R2_ACCESS_KEY_ID,
        secret_access_key=settings.object_storage_secret_access_key,
        presign_ttl_seconds=600,
        timeout_seconds=5,
        max_attempts=1,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(r2_reply)),
        retry_base_delay_seconds=0,
    )
    wan = RunPodVideoProvider(
        VideoProviderName.runpod_wan,
        client=RunPodClient(
            settings.runpod_api_key,
            timeout_seconds=5,
            max_attempts=1,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(runpod_reply)),
            retry_base_delay_seconds=0,
        ),
        storage=bucket,
        endpoint_id=WAN_ENDPOINT,
        capabilities=wan_capabilities(settings.runpod_model_wan_i2v),
        gpu_seconds_per_output_second=10.0,
        operation_timeout_seconds=settings.video_operation_timeout_seconds,
    )
    providers = VideoProviders(wan)
    scan = Scan()
    client = account_client(db_session, settings, storage=storage)
    with capturing_logs() as logs:
        async with client as api:
            owner_id = uuid.UUID(str((await sign_in(api, EMAIL))["id"]))
            project = make_project(ProjectStage.animation)
            project.owner_id = owner_id
            scene = add_scene(project)
            scene.motion_prompt = "The lava glows and slowly flows to the right."
            add_image(scene, ContentStatus.approved)
            add_audio(scene, ContentStatus.approved).duration_ms = 5000
            db_session.add(project)
            await db_session.flush()
            await write_scene_images(db_session, storage, project)

            # A refused upload quoting the secrets: the error the job would store.
            r2_refusal = _echo(403)
            with pytest.raises(ProviderError) as refused:
                await S3ObjectStorage(
                    endpoint=settings.object_storage_endpoint,
                    bucket="media",
                    access_key_id=R2_ACCESS_KEY_ID,
                    secret_access_key=settings.object_storage_secret_access_key,
                    presign_ttl_seconds=600,
                    timeout_seconds=5,
                    max_attempts=1,
                    http_client=httpx.AsyncClient(
                        transport=httpx.MockTransport(lambda _request: r2_refusal)
                    ),
                ).put("probe.png", b"x", "image/png")
            for secret in (RUNPOD_KEY, R2_SECRET):
                _assert_absent(secret, str(refused.value), "an object storage error")

            pricing = scan.keep(await api.get("/video-pricing")).json()
            assert pricing["ai"]["provider"] == "runpod_wan"
            estimate = scan.keep(await api.get(f"/projects/{project.id}/clips/estimate")).json()
            queued = scan.keep(
                await api.post(
                    f"/projects/{project.id}/clips/generate",
                    json={"expected_cost_usd": estimate["total_usd"]},
                    headers=csrf(api),
                )
            )
            assert queued.status_code == 202, queued.text
            job = await db_session.get(Job, uuid.UUID(queued.json()["jobs"][0]["id"]))
            assert job is not None and job.target_id is not None
            with pytest.raises(ProviderError) as failed:
                await run_clip_job(
                    db_session,
                    job.id,
                    job.target_id,
                    video_providers=providers,
                    storage=storage,
                    animation=JobContext.from_settings(settings).animation,
                    pricing=VideoPricing.from_settings(settings),
                )
            job = await db_session.get(Job, job.id, populate_existing=True)
            assert job is not None
            set_job_status(job, JobStatus.running)
            await fail_job(db_session, job, failed.value)
            await db_session.flush()
            for path in (
                f"/jobs/{job.id}",
                f"/projects/{project.id}",
                f"/scenes/{scene.id}/clips",
                f"/projects/{project.id}/spending",
                f"/projects/{project.id}/clips/estimate",
                "/health",
                "http://test/openapi.json",
            ):
                scan.keep(await api.get(path))

    # The calls happened, the errors quoted the secrets, and what was stored is masked.
    assert [sent.method for sent in to_runpod] == ["POST", "GET"]
    assert {sent.method for sent in to_r2} == {"PUT", "DELETE"}
    assert "[REDACTED]" in scan.parts[scan.parts.index(f"GET http://test/api/v1/jobs/{job.id}") + 2]
    # The RunPod key goes to RunPod in the Authorization header, and nowhere else.
    for sent in to_runpod:
        assert f"Bearer {RUNPOD_KEY}" in sent.headers
        for where in (sent.url, sent.body):
            _assert_absent(RUNPOD_KEY, where, "a RunPod request")
        _assert_absent(R2_SECRET, sent.url + sent.headers + sent.body, "a RunPod request")
    for sent in to_r2:
        for secret in (RUNPOD_KEY, R2_SECRET):
            _assert_absent(secret, sent.url + sent.headers + sent.body, "an object storage request")
    for secret in (RUNPOD_KEY, R2_SECRET):
        _assert_absent(secret, str(failed.value), "a provider error")
        _assert_absent(secret, "\n".join(scan.parts), "an API response")
        _assert_absent(secret, logs.stream.getvalue(), "a log line")
        for record in logs.records:
            if record.name.startswith("app."):
                raw = f"{record.msg} {record.args} {record.exc_text or ''}"
                _assert_absent(secret, raw, f"a raw log record of {record.name}")
        _assert_absent(secret, await _all_rows_as_text(db_session), "a database row")


# --- M28: the platform's ElevenLabs key -------------------------------------------------------

ELEVENLABS_SHAPED = "sk_EXPOSURE0123456789abcdef0123456789abcdef01234567"
ELEVENLABS_OTHER_SHAPE = "el-exposure-test-key-0123456789-abcdefgh"
ELEVENLABS_VOICE = "ExposureVoice0000001"


@pytest.mark.parametrize(
    "key", [ELEVENLABS_SHAPED, ELEVENLABS_OTHER_SHAPE], ids=["sk-shaped", "other-shape"]
)
async def test_the_elevenlabs_key_leaks_nowhere(
    key: str, db_session: AsyncSession, storage: LocalStorage
) -> None:
    """Narration audio of an ElevenLabs project queued through the API (no Gemini key) and
    run against a stub of ElevenLabs: once it succeeds, once it is rate limited and then
    rejected, both answers quoting the key back. The key is sent only in the `xi-api-key`
    header and appears in no response, log line, raw log record of our code, or row."""
    settings = account_settings(elevenlabs_engine="elevenlabs", elevenlabs_api_key=SecretStr(key))
    mp3 = await sine_mp3(1.0)
    replies: list[httpx.Response] = [
        speech(mp3, aligned=alignment("Lava flows.")),
        http_status(429, f'{{"detail": {{"message": "slow down, {key}"}}}}'),
        http_status(400, f'{{"detail": {{"message": "invalid request for key {key}"}}}}'),
    ]
    to_elevenlabs: list[_Sent] = []

    def reply(request: httpx.Request) -> httpx.Response:
        _recorded(request, to_elevenlabs)
        return replies.pop(0)

    elevenlabs = ElevenLabsTtsProvider(
        api_key=SecretStr(key),
        model="eleven_v3",
        timeout_seconds=5,
        max_attempts=3,
        price_usd_per_1k_chars=0.08,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
        retry_base_delay_seconds=0,
    )
    scan = Scan()
    client = account_client(db_session, settings, storage=storage)
    with capturing_logs() as logs:
        async with client as api:
            owner_id = uuid.UUID(str((await sign_in(api, EMAIL))["id"]))
            project = make_project(ProjectStage.voiceover)
            project.owner_id = owner_id
            project.tts_provider = TtsProviderName.elevenlabs
            project.voice_name = ELEVENLABS_VOICE
            add_scene(project)
            add_scene(project)
            db_session.add(project)
            await db_session.flush()
            queued = scan.keep(
                await api.post(f"/projects/{project.id}/audio/generate", headers=csrf(api))
            )
            assert queued.status_code == 202, queued.text
            context = dataclasses.replace(JobContext.from_settings(settings), storage=storage)
            for outcome, queued_job in zip(
                ("succeeds", "rejected"), queued.json()["jobs"], strict=True
            ):
                job = await db_session.get(Job, uuid.UUID(queued_job["id"]))
                assert job is not None and job.payload["platform_engine"] is True
                bound = dataclasses.replace(
                    await bind_owner_key(db_session, job, context),
                    tts_providers=TtsProviders(
                        {TtsProviderName.elevenlabs: elevenlabs},
                        default=TtsProviderName.gemini,
                    ),
                )
                try:
                    with collect_usage() as usages:
                        await HANDLERS[JobType.generate_audio](db_session, job, bound)
                    # As the runner records it (the job was billed).
                    await record_usages(db_session, job, usages, context.gemini_prices)
                    assert outcome == "succeeds"
                    set_job_status(job, JobStatus.running)
                    set_job_status(job, JobStatus.succeeded)
                except ProviderPermanentError as error:
                    assert outcome == "rejected"
                    await db_session.rollback()
                    job = await db_session.get(Job, job.id)
                    assert job is not None
                    set_job_status(job, JobStatus.running)
                    await fail_job(db_session, job, error)
                await db_session.flush()
                scan.keep(await api.get(f"/jobs/{job.id}"))
            for path in (
                f"/projects/{project.id}",
                f"/projects/{project.id}/spending",
                "/tts-providers",
                "http://test/openapi.json",
            ):
                scan.keep(await api.get(path))

    assert [sent.method for sent in to_elevenlabs] == ["POST", "POST", "POST"]
    for sent in to_elevenlabs:
        assert json.loads(sent.headers)["xi-api-key"] == key
        _assert_absent(key, sent.url + sent.body, "an ElevenLabs request")
    assert job is not None
    rejected = scan.parts[scan.parts.index(f"GET http://test/api/v1/jobs/{job.id}") + 2]
    assert "ElevenLabs HTTP 400" in rejected and "[REDACTED]" in rejected
    costs = await _all_rows_as_text(db_session)
    assert '"provider":"elevenlabs"' in costs
    _assert_absent(key, "\n".join(scan.parts), "an API response")
    _assert_absent(key, logs.stream.getvalue(), "a log line")
    for record in logs.records:
        if record.name.startswith("app."):
            raw = f"{record.msg} {record.args} {record.exc_text or ''}"
            _assert_absent(key, raw, f"a raw log record of {record.name}")
    _assert_absent(key, costs, "a database row")


# --- M31b: the same ElevenLabs key, for clip sounds -------------------------------------------


@pytest.mark.parametrize(
    "key", [ELEVENLABS_SHAPED, ELEVENLABS_OTHER_SHAPE], ids=["sk-shaped", "other-shape"]
)
async def test_the_elevenlabs_key_of_clip_sounds_leaks_nowhere(
    key: str, db_session: AsyncSession, storage: LocalStorage
) -> None:
    """Two clip sounds queued through the API at the price shown and run against a stub of
    ElevenLabs Sound Effects: one succeeds; one is rate limited and then rejected, both
    answers quoting the key back. The key is sent only in the `xi-api-key` header and
    appears in no response, log line, raw log record of our code, or row."""
    settings = account_settings(
        ambience_provider="elevenlabs_sfx", elevenlabs_api_key=SecretStr(key)
    )
    mp3 = await sine_mp3(1.0)
    replies: list[httpx.Response] = [
        sound(mp3),
        http_status(429, f'{{"detail": {{"message": "slow down, {key}"}}}}'),
        http_status(400, f'{{"detail": {{"message": "invalid request for key {key}"}}}}'),
    ]
    to_elevenlabs: list[_Sent] = []

    def reply(request: httpx.Request) -> httpx.Response:
        _recorded(request, to_elevenlabs)
        return replies.pop(0)

    sfx = ElevenLabsSfxProvider(
        api_key=SecretStr(key),
        model="eleven_text_to_sound_v3",
        timeout_seconds=5,
        max_attempts=3,
        price_usd_per_second=0.002,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
        retry_base_delay_seconds=0,
    )
    scan = Scan()
    client = account_client(db_session, settings, storage=storage)
    job: Job | None = None
    with capturing_logs() as logs:
        async with client as api:
            owner_id = uuid.UUID(str((await sign_in(api, EMAIL))["id"]))
            project = make_project(ProjectStage.animation)
            project.owner_id = owner_id
            scene = add_scene(project)
            scene.ambience_prompt = "Wind over a quiet lava field."
            add_image(scene, ContentStatus.approved)
            add_audio(scene, ContentStatus.approved).duration_ms = 5000
            db_session.add(project)
            await db_session.flush()
            clip = await finish_clip(db_session, storage, project, await tiny_mp4())
            sound_path = f"/scenes/{scene.id}/clips/{clip.id}/ambience"
            context = dataclasses.replace(
                JobContext.from_settings(settings),
                storage=storage,
                video_providers=VideoProviders(FakeVideoProvider(b""), ambience=sfx),
            )
            for outcome in ("succeeds", "rejected"):
                offer = scan.keep(await api.get(sound_path))
                assert offer.json()["can_generate"] is True, offer.text
                queued = scan.keep(
                    await api.post(
                        f"{sound_path}/generate",
                        json={"expected_cost_usd": offer.json()["cost_usd"]},
                        headers=csrf(api),
                    )
                )
                assert queued.status_code == 202, queued.text
                job = await db_session.get(Job, uuid.UUID(queued.json()["id"]))
                assert job is not None and job.payload["platform_engine"] is True
                bound = await bind_owner_key(db_session, job, context)
                try:
                    with collect_usage() as usages:
                        await HANDLERS[JobType.generate_ambience](db_session, job, bound)
                    await record_usages(db_session, job, usages, context.gemini_prices)
                    assert outcome == "succeeds"
                    set_job_status(job, JobStatus.running)
                    set_job_status(job, JobStatus.succeeded)
                except ProviderPermanentError as error:
                    assert outcome == "rejected"
                    await db_session.rollback()
                    job = await db_session.get(Job, job.id)
                    assert job is not None
                    set_job_status(job, JobStatus.running)
                    await fail_job(db_session, job, error)
                await db_session.flush()
                scan.keep(await api.get(f"/jobs/{job.id}"))
            for path in (
                sound_path,
                f"/projects/{project.id}",
                f"/projects/{project.id}/spending",
                "/video-pricing",
                "http://test/openapi.json",
            ):
                scan.keep(await api.get(path))

    assert [sent.method for sent in to_elevenlabs] == ["POST", "POST", "POST"]
    for sent in to_elevenlabs:
        assert json.loads(sent.headers)["xi-api-key"] == key
        _assert_absent(key, sent.url + sent.body, "an ElevenLabs request")
    assert job is not None
    rejected = scan.parts[scan.parts.index(f"GET http://test/api/v1/jobs/{job.id}") + 2]
    assert "ElevenLabs HTTP 400" in rejected and "[REDACTED]" in rejected
    rows = await _all_rows_as_text(db_session)
    assert '"provider":"elevenlabs"' in rows and '"kind":"ambience"' in rows
    _assert_absent(key, "\n".join(scan.parts), "an API response")
    _assert_absent(key, logs.stream.getvalue(), "a log line")
    for record in logs.records:
        if record.name.startswith("app."):
            raw = f"{record.msg} {record.args} {record.exc_text or ''}"
            _assert_absent(key, raw, f"a raw log record of {record.name}")
    _assert_absent(key, rows, "a database row")


# --- M40: admin passwords -------------------------------------------------------------------------

ADMIN_PASSWORD = "Exposure-Test-Passphrase-42"  # noqa: S105 (a test value)
NEW_ADMIN_PASSWORD = "Another-Exposure-Phrase-77"  # noqa: S105 (a test value)


async def test_admin_passwords_appear_in_no_response_log_line_or_row(
    db_session: AsyncSession,
) -> None:
    """Every admin sign-in path with a password (right, wrong, unknown email, too long, the
    code step, a change with a wrong and a too short password, a change, turning TOTP on and
    off): neither password reaches a response, a log line, a raw log record, or a row."""
    from app.db.enums import UserRole
    from app.db.models.user import User
    from app.security import totp
    from app.services import admin_auth_service
    from tests.integration.test_admin_auth import ADMIN, ORIGIN, _admin_settings
    from tests.integration.test_auth import FakeIdentityProvider, _client

    admin = User(email=ADMIN, display_name="Root", role=UserRole.admin, acknowledgements=[])
    admin_auth_service.set_password(admin, ADMIN_PASSWORD)
    db_session.add(admin)
    await db_session.flush()
    scan = Scan()

    def headers(api: httpx.AsyncClient) -> dict[str, str]:
        return {"X-CSRF-Token": api.cookies["admin_csrf"], **ORIGIN}

    async def login(api: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
        return scan.keep(
            await api.post(
                "/auth/admin/login", json={"email": email, "password": password}, headers=ORIGIN
            )
        )

    with capturing_logs() as logs:
        async with _client(db_session, _admin_settings(), FakeIdentityProvider()) as api:
            assert (await login(api, ADMIN, ADMIN_PASSWORD + "x")).status_code == 401
            assert (await login(api, "nobody@example.com", ADMIN_PASSWORD)).status_code == 401
            assert (await login(api, ADMIN, ADMIN_PASSWORD * 40)).status_code == 422
            assert (await login(api, ADMIN, ADMIN_PASSWORD)).status_code == 200
            for body in (
                {"current_password": ADMIN_PASSWORD + "x", "new_password": NEW_ADMIN_PASSWORD},
                {"current_password": ADMIN_PASSWORD, "new_password": NEW_ADMIN_PASSWORD[:11]},
                {"current_password": ADMIN_PASSWORD, "new_password": NEW_ADMIN_PASSWORD},
            ):
                scan.keep(await api.post("/auth/admin/password", json=body, headers=headers(api)))
            setup = scan.keep(await api.post("/auth/admin/totp/setup", headers=headers(api)))
            secret = setup.json()["secret"]
            code = totp.code_at(secret, time.time())
            enable = {"code": code}
            scan.keep(await api.post("/auth/admin/totp/enable", json=enable, headers=headers(api)))
            challenge = (await login(api, ADMIN, NEW_ADMIN_PASSWORD)).json()["challenge"]
            step_code = totp.code_at(secret, time.time() + 30)
            scan.keep(
                await api.post(
                    "/auth/admin/login/totp",
                    json={"challenge": challenge, "code": step_code},
                    headers=ORIGIN,
                )
            )
            disable = {"password": ADMIN_PASSWORD, "code": "000000"}
            scan.keep(
                await api.post("/auth/admin/totp/disable", json=disable, headers=headers(api))
            )

    assert scan.count == 12
    for password in (ADMIN_PASSWORD, NEW_ADMIN_PASSWORD):
        _assert_absent(password, "\n".join(scan.parts), "an API response")
        _assert_absent(password, logs.stream.getvalue(), "a log line")
        for record in logs.records:
            if record.name.startswith("app."):
                raw = f"{record.msg} {record.args} {record.exc_text or ''}"
                _assert_absent(password, raw, f"a raw log record of {record.name}")
        _assert_absent(password, await _all_rows_as_text(db_session), "a database row")
