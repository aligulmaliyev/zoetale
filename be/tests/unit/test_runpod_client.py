"""The RunPod client against an HTTP stub (M25): `/run` is paid work, so it is retried only
when rate limited; a timeout or a 5xx may already have queued a job."""

import httpx
import pytest

from app.errors import ProviderPermanentError, ProviderTransientError
from app.providers.runpod_client import RunPodPolicy
from tests.fakes.runpod_http import (
    TEST_RUNPOD_KEY,
    RunPodHttpStub,
    http_status,
    job_status,
    raise_error,
    run_accepted,
)

POLICY = RunPodPolicy(execution_timeout_seconds=300, ttl_seconds=900)


@pytest.mark.parametrize(
    "reply",
    [
        raise_error(httpx.ReadTimeout),
        raise_error(httpx.ConnectError),
        http_status(500),
        http_status(503),
        http_status(408),
    ],
)
async def test_run_is_never_retried_after_a_timeout_or_server_error(
    reply: httpx.Response,
) -> None:
    stub = RunPodHttpStub(reply, run_accepted())

    with pytest.raises(ProviderTransientError) as raised:
        await stub.client().run("endpoint", {"prompt": "p"}, POLICY)

    assert stub.paths("/run") == ["/v2/endpoint/run"]
    assert TEST_RUNPOD_KEY not in raised.value.message


async def test_run_is_retried_when_rate_limited() -> None:
    stub = RunPodHttpStub(http_status(429), run_accepted("job-7"))

    job_id = await stub.client().run("endpoint", {"prompt": "p"}, POLICY)

    assert job_id == "job-7"
    assert len(stub.paths("/run")) == 2


async def test_run_sends_the_policy_in_milliseconds_and_the_key_only_in_the_header() -> None:
    stub = RunPodHttpStub(run_accepted())

    await stub.client().run("endpoint", {"prompt": "p"}, POLICY)

    (request,) = stub.requests
    assert request.body == {
        "input": {"prompt": "p"},
        "policy": {"executionTimeout": 300_000, "ttl": 900_000},
    }
    assert request.authorization == f"Bearer {TEST_RUNPOD_KEY}"


async def test_a_rejected_run_is_permanent_and_not_retried() -> None:
    stub = RunPodHttpStub(http_status(400, f"bad input; key {TEST_RUNPOD_KEY}"))

    with pytest.raises(ProviderPermanentError) as raised:
        await stub.client().run("endpoint", {}, POLICY)

    assert raised.value.details["status_code"] == 400
    assert TEST_RUNPOD_KEY not in raised.value.message
    assert len(stub.paths("/run")) == 1


async def test_status_is_retried_and_reports_times_in_milliseconds() -> None:
    stub = RunPodHttpStub(
        http_status(503),
        job_status("COMPLETED", delay_ms=2500, execution_ms=61000, output={"ok": True}),
    )

    status = await stub.client().status("endpoint", "job-1")

    assert status is not None
    assert (status.status, status.delay_ms, status.execution_ms) == ("COMPLETED", 2500, 61000)
    assert len(stub.paths("/status/job-1")) == 2


async def test_an_expired_job_is_unknown() -> None:
    stub = RunPodHttpStub(http_status(404))

    assert await stub.client().status("endpoint", "job-1") is None
