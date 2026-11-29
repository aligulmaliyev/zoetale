"""The SigV4 query presigner (M25) against the worked example of the AWS documentation,
and the retries of every object storage call (all idempotent) on transient errors."""

from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.errors import ProviderTransientError
from app.providers.object_storage import (
    OBJECT_STORAGE_MAX_ATTEMPTS,
    S3ObjectStorage,
    presign_url,
)

# "Authenticating Requests: Using Query Parameters (AWS Signature Version 4)", Example
# (checked 2026-11-16). The credentials are the documentation's examples, not real keys.
AWS_EXAMPLE_URL = (
    "https://examplebucket.s3.amazonaws.com/test.txt?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20130524%2Fus-east-1%2Fs3%2Faws4_request"
    "&X-Amz-Date=20130524T000000Z&X-Amz-Expires=86400&X-Amz-SignedHeaders=host"
    "&X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"
)
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # noqa: S105 (the AWS example)


def test_presign_get_matches_the_aws_example() -> None:
    url = presign_url(
        "GET",
        "https://examplebucket.s3.amazonaws.com/test.txt",
        access_key_id="AKIAIOSFODNN7EXAMPLE",
        secret_access_key=SECRET,
        region="us-east-1",
        expires_seconds=86400,
        now=datetime(2013, 5, 24, tzinfo=UTC),
    )

    assert url == AWS_EXAMPLE_URL
    assert SECRET not in url


def test_a_presigned_put_signs_its_content_type() -> None:
    """The upload must send exactly the signed Content-Type (R2 refuses another one)."""
    common = {
        "access_key_id": "AKIAIOSFODNN7EXAMPLE",
        "secret_access_key": SECRET,
        "region": "auto",
        "expires_seconds": 3600,
        "now": datetime(2026, 11, 16, tzinfo=UTC),
    }
    url = "https://account.r2.cloudflarestorage.com/bucket/runpod/abc/clip.mp4"
    as_mp4 = presign_url("PUT", url, content_type="video/mp4", **common)  # type: ignore[arg-type]
    as_png = presign_url("PUT", url, content_type="image/png", **common)  # type: ignore[arg-type]

    query = parse_qs(urlsplit(as_mp4).query)
    assert query["X-Amz-SignedHeaders"] == ["content-type;host"]
    assert query["X-Amz-Signature"] != parse_qs(urlsplit(as_png).query)["X-Amz-Signature"]


# --- Retries: every call is idempotent ------------------------------------------------------

STORAGE_SECRET = "r2-test-secret-0123456789abcdefghijklmnopqrstuv"  # noqa: S105 (a test value)
KEY = "runpod/token/clip.mp4"


def _failure(kind: str) -> Callable[[httpx.Request], httpx.Response]:
    def reply(request: httpx.Request) -> httpx.Response:
        if kind == "503":
            return httpx.Response(503, text="unavailable")
        error_type = httpx.ConnectError if kind == "connect" else httpx.ReadTimeout
        # Some network errors quote the URL: it carries a signature.
        raise error_type(f"stub network error for {request.url}", request=request)

    return reply


class FlakyR2:
    """Fails the first `failures` requests the given way, then answers like R2."""

    def __init__(self, failures: int, kind: str) -> None:
        self.failures = failures
        self.kind = kind
        self.methods: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.methods.append(request.method)
        if len(self.methods) <= self.failures:
            return _failure(self.kind)(request)
        return httpx.Response(200, content=b"video" if request.method == "GET" else b"")

    def storage(self) -> S3ObjectStorage:
        return S3ObjectStorage(
            endpoint="https://account.r2.cloudflarestorage.com",
            bucket="bucket",
            access_key_id="AKIAIOSFODNN7EXAMPLE",
            secret_access_key=SecretStr(STORAGE_SECRET),
            presign_ttl_seconds=3600,
            timeout_seconds=5,
            max_attempts=OBJECT_STORAGE_MAX_ATTEMPTS,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(self.handle)),
            retry_base_delay_seconds=0,
        )


async def _call(storage: S3ObjectStorage, method: str) -> object:
    match method:
        case "PUT":
            await storage.put(KEY, b"frame", "image/png")
            return None
        case "GET":
            return await storage.get(KEY)
        case "HEAD":
            return await storage.exists(KEY)
        case _:
            await storage.delete(KEY)
            return None


@pytest.mark.parametrize("kind", ["connect", "timeout", "503"])
@pytest.mark.parametrize("method", ["PUT", "GET", "HEAD", "DELETE"])
async def test_object_storage_retries_transient_errors_until_its_last_attempt(
    method: str, kind: str
) -> None:
    r2 = FlakyR2(OBJECT_STORAGE_MAX_ATTEMPTS - 1, kind)

    result = await _call(r2.storage(), method)

    assert r2.methods == [method] * OBJECT_STORAGE_MAX_ATTEMPTS
    assert result == {"PUT": None, "GET": b"video", "HEAD": True, "DELETE": None}[method]


async def test_a_network_error_names_its_reason_without_the_signed_url() -> None:
    r2 = FlakyR2(OBJECT_STORAGE_MAX_ATTEMPTS, "connect")

    with pytest.raises(ProviderTransientError) as failed:
        await r2.storage().get(KEY)

    assert len(r2.methods) == OBJECT_STORAGE_MAX_ATTEMPTS
    assert failed.value.message.startswith(
        "Object storage network error: ConnectError: stub network error for <url>"
    )
    assert "X-Amz" not in failed.value.message
    assert "https://" not in failed.value.message
    assert failed.value.__cause__ is None
