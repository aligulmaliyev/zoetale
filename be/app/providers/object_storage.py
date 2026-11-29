"""Object storage over the S3 API (Cloudflare R2), as presigned URLs (M25).

RunPod workers get their inputs from presigned GET URLs and upload their video to a
presigned PUT URL; the app uploads inputs, downloads results, and deletes objects through
presigned URLs too, so one signer covers everything and no SDK is needed (boto3 is large
and synchronous; `presign_url` is the AWS Signature Version 4 query-string algorithm).

Checked on 2026-11-16:
- AWS "Authenticating Requests: Using Query Parameters (AWS Signature Version 4)": the
  algorithm, `UNSIGNED-PAYLOAD`, and the worked example `test_object_storage.py` repeats.
- Cloudflare R2 "Presigned URLs": GET, HEAD, PUT, and DELETE can be presigned; a URL lasts
  from 1 second to 7 days (`X-Amz-Expires`); the signing region is `auto`; a PUT signed with
  a Content-Type must send exactly that Content-Type; one PUT holds up to 5 GiB. Lifecycle
  rules can delete objects under a prefix after N days ("typically within 24 hours" of
  expiry), which is the fallback cleanup for `RUNPOD_PREFIX`.

Every call (PUT, GET, HEAD, DELETE of one key) is free and idempotent, and paid work depends
on it: a network error, a timeout, 408, 429, and 5xx are retried with backoff, longer than a
provider call (2026-11-18: R2 refused connections from the app for minutes while a finished
clip waited to be downloaded).
"""

import asyncio
import hashlib
import hmac
import html
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.errors import ProviderError, ProviderPermanentError, ProviderTransientError
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry
from app.security.redaction import redact, register_secret

logger = logging.getLogger(__name__)

ALGORITHM = "AWS4-HMAC-SHA256"
UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"
R2_REGION = "auto"
SERVICE = "s3"
# Every object the app writes for RunPod lives under this prefix (the bucket's lifecycle
# rule deletes it after a day; docs/runpod.md).
RUNPOD_PREFIX = "runpod/"
_UNRESERVED = "-_.~"
_TRANSIENT_STATUS_CODES = frozenset({408, 429})
_MAX_ERROR_MESSAGE_CHARS = 300
# Five attempts, waiting about 2, 4, 8, and 16 s (halved at most by jitter) between them:
# up to half a minute of retries for one call.
OBJECT_STORAGE_MAX_ATTEMPTS = 5
OBJECT_STORAGE_RETRY_BASE_DELAY_SECONDS = 2.0
# M49: one PUT holds up to 5 GiB (R2); media files are far smaller.
MAX_SINGLE_PUT_BYTES = 5 * 1024**3
STREAM_CHUNK_BYTES = 64 * 1024
# A presigned URL carries a signature: never part of an error message.
_URL_PATTERN = re.compile(r"https?://\S+")


@dataclass(frozen=True)
class ObjectInfo:
    size: int
    etag: str


@dataclass(frozen=True)
class ObjectEntry:
    key: str
    size: int
    last_modified: datetime | None = None


class ObjectExistsError(ProviderPermanentError):
    """M49: a conditional PUT found another object under the key (never overwritten)."""


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def signing_key(secret_access_key: str, date: str, region: str, service: str = SERVICE) -> bytes:
    date_key = _hmac(f"AWS4{secret_access_key}".encode(), date)
    return _hmac(_hmac(_hmac(date_key, region), service), "aws4_request")


def presign_url(
    method: str,
    url: str,
    *,
    access_key_id: str,
    secret_access_key: str,
    region: str,
    expires_seconds: int,
    now: datetime,
    content_type: str | None = None,
    service: str = SERVICE,
    extra_query: Mapping[str, str] | None = None,
    extra_headers: Mapping[str, str] | None = None,
) -> str:
    """`url` (scheme, host, and an unencoded object path) presigned for `method` (pure).

    Only `host` is signed, plus `content-type` when given: the request must then send
    exactly that header. The payload is not signed (`UNSIGNED-PAYLOAD`), as for every
    presigned S3 URL. M49: `extra_headers` (e.g. `x-amz-copy-source`) are signed too and
    must be sent exactly.
    """
    parts = urlsplit(url)
    if parts.query or not parts.scheme or not parts.netloc:
        raise ValueError("Presign a URL with a scheme, a host, and no query.")
    timestamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    date = timestamp[:8]
    scope = f"{date}/{region}/{service}/aws4_request"
    headers = {"host": parts.netloc}
    if content_type is not None:
        headers["content-type"] = content_type.strip()
    for name, value in (extra_headers or {}).items():
        headers[name.lower()] = value.strip()
    signed_headers = ";".join(sorted(headers))
    query = {
        "X-Amz-Algorithm": ALGORITHM,
        "X-Amz-Credential": f"{access_key_id}/{scope}",
        "X-Amz-Date": timestamp,
        "X-Amz-Expires": str(expires_seconds),
        "X-Amz-SignedHeaders": signed_headers,
        # M43: a request's own parameters (ListObjectsV2) are signed with the rest.
        **(extra_query or {}),
    }
    canonical_query = "&".join(
        f"{quote(name, safe=_UNRESERVED)}={quote(value, safe=_UNRESERVED)}"
        for name, value in sorted(query.items())
    )
    canonical_path = quote(parts.path or "/", safe=_UNRESERVED + "/")
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in sorted(headers))
    canonical_request = "\n".join(
        (
            method.upper(),
            canonical_path,
            canonical_query,
            canonical_headers,
            signed_headers,
            UNSIGNED_PAYLOAD,
        )
    )
    string_to_sign = "\n".join(
        (ALGORITHM, timestamp, scope, hashlib.sha256(canonical_request.encode()).hexdigest())
    )
    signature = hmac.new(
        signing_key(secret_access_key, date, region, service),
        string_to_sign.encode(),
        hashlib.sha256,
    ).hexdigest()
    return (
        f"{parts.scheme}://{parts.netloc}{canonical_path}?{canonical_query}"
        f"&X-Amz-Signature={signature}"
    )


class S3ObjectStorage:
    """A bucket on an S3-compatible endpoint (R2: `https://<account>.r2.cloudflarestorage.com`),
    addressed path-style. The secret key only ever signs; it is never sent."""

    def __init__(
        self,
        *,
        endpoint: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: SecretStr,
        presign_ttl_seconds: int,
        timeout_seconds: float,
        max_attempts: int,
        region: str = R2_REGION,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        self._base_url = f"{endpoint.rstrip('/')}/{bucket}"
        self._bucket = bucket
        self._access_key_id = access_key_id
        register_secret(secret_access_key.get_secret_value())
        self._secret_access_key = secret_access_key
        self._ttl_seconds = presign_ttl_seconds
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._region = region
        self._http = http_client or httpx.AsyncClient()
        self._clock = clock
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> "S3ObjectStorage":
        return cls(
            endpoint=settings.object_storage_endpoint,
            bucket=settings.object_storage_bucket,
            access_key_id=settings.object_storage_access_key_id,
            secret_access_key=settings.object_storage_secret_access_key,
            presign_ttl_seconds=settings.object_storage_presign_ttl_seconds,
            timeout_seconds=settings.runpod_timeout_seconds,
            max_attempts=OBJECT_STORAGE_MAX_ATTEMPTS,
            retry_base_delay_seconds=OBJECT_STORAGE_RETRY_BASE_DELAY_SECONDS,
        )

    def _presign(
        self,
        method: str,
        key: str,
        content_type: str | None = None,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
        query: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> str:
        if not key or key.startswith("/"):
            raise ValueError(f"Invalid object key: {key!r}")
        return presign_url(
            method,
            f"{self._base_url}/{key}",
            access_key_id=self._access_key_id,
            secret_access_key=self._secret_access_key.get_secret_value(),
            region=self._region,
            expires_seconds=ttl_seconds if ttl_seconds is not None else self._ttl_seconds,
            now=now if now is not None else self._clock(),
            content_type=content_type,
            extra_query=query,
            extra_headers=headers,
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    def now(self) -> datetime:
        return self._clock()

    def presign_get(
        self,
        key: str,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
        query: Mapping[str, str] | None = None,
    ) -> str:
        """M49: `query` adds signed response overrides (`response-content-type`,
        `response-content-disposition`); `now` lets a caller sign with a rounded time."""
        return self._presign("GET", key, ttl_seconds=ttl_seconds, now=now, query=query)

    def presign_put(self, key: str, content_type: str) -> str:
        return self._presign("PUT", key, content_type)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        async def attempt() -> None:
            response = await self._send(
                "PUT",
                self.presign_put(key, content_type),
                content=data,
                headers={"Content-Type": content_type},
            )
            _raise_for_status(response, "upload")

        await self._retry(attempt, "Object storage upload")

    async def get(self, key: str) -> bytes | None:
        async def attempt() -> bytes | None:
            response = await self._send("GET", self.presign_get(key))
            if response.status_code == httpx.codes.NOT_FOUND:
                return None
            _raise_for_status(response, "download")
            return response.content

        return await self._retry(attempt, "Object storage download")

    async def exists(self, key: str) -> bool:
        async def attempt() -> bool:
            response = await self._send("HEAD", self._presign("HEAD", key))
            if response.status_code == httpx.codes.NOT_FOUND:
                return False
            _raise_for_status(response, "lookup")
            return True

        return await self._retry(attempt, "Object storage lookup")

    async def count_objects(self, prefix: str, *, max_pages: int = 20) -> int:
        """M43: how many objects start with `prefix` (ListObjectsV2, 1,000 per page, at most
        `max_pages` pages: a larger count is reported as that bound)."""
        total = 0
        token: str | None = None
        for _ in range(max_pages):
            query = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
            if token is not None:
                query["continuation-token"] = token
            url = presign_url(
                "GET",
                f"{self._base_url}/",
                access_key_id=self._access_key_id,
                secret_access_key=self._secret_access_key.get_secret_value(),
                region=self._region,
                expires_seconds=self._ttl_seconds,
                now=self._clock(),
                extra_query=query,
            )

            async def attempt(url: str = url) -> httpx.Response:
                response = await self._send("GET", url)
                _raise_for_status(response, "list")
                return response

            response = await self._retry(attempt, "Object storage list")
            count, token = parse_list_page(response.text)
            total += count
            if token is None:
                break
        return total

    async def delete(self, key: str) -> None:
        async def attempt() -> None:
            response = await self._send("DELETE", self._presign("DELETE", key))
            if response.status_code != httpx.codes.NOT_FOUND:
                _raise_for_status(response, "delete")

        await self._retry(attempt, "Object storage delete")

    # --- M49: published media (never overwritten) ----------------------------------------

    async def head(self, key: str) -> ObjectInfo | None:
        """The object's size and ETag, or None when there is none."""

        async def attempt() -> ObjectInfo | None:
            response = await self._send("HEAD", self._presign("HEAD", key))
            if response.status_code == httpx.codes.NOT_FOUND:
                return None
            _raise_for_status(response, "lookup")
            return ObjectInfo(
                size=int(response.headers.get("content-length", "0")),
                etag=response.headers.get("etag", "").strip('"'),
            )

        return await self._retry(attempt, "Object storage lookup")

    async def put_new(
        self,
        key: str,
        *,
        content_type: str,
        size: int,
        md5_hex: str,
        body: Callable[[], bytes | AsyncIterator[bytes]],
    ) -> None:
        """Create `key` only if it does not exist (`If-None-Match: *`). A `412` whose
        object has our bytes (its ETag is their MD5: an earlier attempt of this call whose
        answer was lost) counts as written; any other object there raises
        `ObjectExistsError`. `body` gives the bytes anew for every attempt."""
        if size > MAX_SINGLE_PUT_BYTES:
            raise ProviderPermanentError(
                "Object storage upload failed: the file is larger than one PUT allows.",
                {"provider": "object_storage", "size": size},
            )

        async def attempt() -> None:
            response = await self._send(
                "PUT",
                self.presign_put(key, content_type),
                content=body(),
                headers={
                    "Content-Type": content_type,
                    "Content-Length": str(size),
                    "If-None-Match": "*",
                },
            )
            if response.status_code == httpx.codes.PRECONDITION_FAILED:
                existing = await self.head(key)
                if existing is not None and existing.etag == md5_hex and existing.size == size:
                    return
                raise ObjectExistsError(
                    "Object storage upload refused: the object already exists.",
                    {"provider": "object_storage", "status_code": 412},
                )
            if response.status_code == httpx.codes.CONFLICT:
                # Another conditional write of the key is in flight: decided on a retry.
                raise ProviderTransientError(
                    "Object storage upload conflicted with another write.",
                    {"provider": "object_storage", "status_code": 409},
                )
            _raise_for_status(response, "upload")

        await self._retry(attempt, "Object storage upload")

    async def copy(self, source_key: str, target_key: str) -> None:
        """A server-side copy inside this bucket (CopyObject); the bytes never leave R2."""
        source = "/" + quote(f"{self._bucket}/{source_key}", safe=_UNRESERVED + "/")

        async def attempt() -> None:
            response = await self._send(
                "PUT",
                self._presign("PUT", target_key, headers={"x-amz-copy-source": source}),
                headers={"x-amz-copy-source": source},
            )
            _raise_for_status(response, "copy")
            # CopyObject can answer 200 with an error document.
            if "<Error>" in response.text:
                raise ProviderTransientError(
                    "Object storage copy failed after it started.",
                    {"provider": "object_storage"},
                )

        await self._retry(attempt, "Object storage copy")

    async def list_objects(self, prefix: str, *, max_pages: int = 1000) -> list[ObjectEntry]:
        """Every object whose key starts with `prefix` (ListObjectsV2, 1,000 per page)."""
        entries: list[ObjectEntry] = []
        token: str | None = None
        for _ in range(max_pages):
            query = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
            if token is not None:
                query["continuation-token"] = token
            url = presign_url(
                "GET",
                f"{self._base_url}/",
                access_key_id=self._access_key_id,
                secret_access_key=self._secret_access_key.get_secret_value(),
                region=self._region,
                expires_seconds=self._ttl_seconds,
                now=self._clock(),
                extra_query=query,
            )

            async def attempt(url: str = url) -> httpx.Response:
                response = await self._send("GET", url)
                _raise_for_status(response, "list")
                return response

            response = await self._retry(attempt, "Object storage list")
            page, token = parse_list_entries(response.text)
            entries.extend(page)
            if token is None:
                break
        return entries

    async def download_to(self, key: str, target: Path) -> bool:
        """Stream an object into `target` (written as `target.part`, then renamed); False
        when there is no such object. Retried from the start on transient errors."""

        async def attempt() -> bool:
            partial = target.with_name(f".{target.name}.part")
            try:
                async with self._http.stream(
                    "GET", self.presign_get(key), timeout=self._timeout_seconds
                ) as response:
                    if response.status_code == httpx.codes.NOT_FOUND:
                        return False
                    if not response.is_success:
                        await response.aread()
                        _raise_for_status(response, "download")
                    with partial.open("wb") as file:
                        async for chunk in response.aiter_bytes(STREAM_CHUNK_BYTES):
                            await asyncio.to_thread(file.write, chunk)
            except httpx.HTTPError as error:
                partial.unlink(missing_ok=True)
                raise ProviderTransientError(
                    f"Object storage network error: {network_error_text(error)}",
                    {"provider": "object_storage"},
                ) from None
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
            partial.replace(target)
            return True

        return await self._retry(attempt, "Object storage download")

    async def iter_object(self, key: str) -> AsyncIterator[bytes]:
        """An object's bytes in chunks, streamed (not retried once it started)."""
        try:
            async with self._http.stream(
                "GET", self.presign_get(key), timeout=self._timeout_seconds
            ) as response:
                if not response.is_success:
                    await response.aread()
                    _raise_for_status(response, "download")
                async for chunk in response.aiter_bytes(STREAM_CHUNK_BYTES):
                    yield chunk
        except httpx.HTTPError as error:
            raise ProviderTransientError(
                f"Object storage network error: {network_error_text(error)}",
                {"provider": "object_storage"},
            ) from None

    async def _send(
        self,
        method: str,
        url: str,
        *,
        content: bytes | AsyncIterator[bytes] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return await self._http.request(
                method, url, content=content, headers=headers, timeout=self._timeout_seconds
            )
        except httpx.HTTPError as error:
            # The URL carries a signature, never the secret; still, it is left out.
            raise ProviderTransientError(
                f"Object storage network error: {network_error_text(error)}",
                {"provider": "object_storage"},
            ) from None

    async def _retry[T](self, attempt: Callable[[], Awaitable[T]], name: str) -> T:
        # Every object operation is idempotent: any transient error is retried.
        return await call_with_retry(
            attempt,
            operation_name=name,
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )


def network_error_text(error: httpx.HTTPError) -> str:
    """The error's class and reason, e.g. "ConnectError: [Errno 8] nodename nor servname
    provided, or not known" (pure); any URL in it is left out, secrets are masked."""
    reason = _URL_PATTERN.sub("<url>", redact(str(error))).strip()
    name = type(error).__name__
    return f"{name}: {reason[:_MAX_ERROR_MESSAGE_CHARS]}" if reason else name


def _raise_for_status(response: httpx.Response, action: str) -> None:
    if response.is_success:
        return
    status_code = response.status_code
    message = (
        f"Object storage {action} failed: HTTP {status_code} "
        f"{redact(response.text)[:_MAX_ERROR_MESSAGE_CHARS]}"
    )
    details: dict[str, object] = {"provider": "object_storage", "status_code": status_code}
    error: ProviderError
    if status_code in _TRANSIENT_STATUS_CODES or status_code >= 500:
        error = ProviderTransientError(message, details)
    else:
        error = ProviderPermanentError(message, details)
    raise error


def _tag_text(body: str, tag: str) -> str | None:
    match = re.search(rf"<{tag}>([^<]*)</{tag}>", body)
    return html.unescape(match.group(1)) if match else None


def parse_list_page(body: str) -> tuple[int, str | None]:
    """Pure: a ListObjectsV2 page's key count and its continuation token (None at the end).
    Read with plain patterns, not an XML parser: only three simple tags are needed."""
    count_text = _tag_text(body, "KeyCount")
    count = int(count_text) if count_text is not None else body.count("<Contents>")
    truncated = (_tag_text(body, "IsTruncated") or "").lower() == "true"
    token = _tag_text(body, "NextContinuationToken")
    return count, token if truncated and token else None


_CONTENTS_PATTERN = re.compile(r"<Contents>(.*?)</Contents>", re.DOTALL)


def parse_list_entries(body: str) -> tuple[list[ObjectEntry], str | None]:
    """Pure (M49): a ListObjectsV2 page's keys with their sizes, and the continuation
    token (None at the end)."""
    entries = []
    for block in _CONTENTS_PATTERN.findall(body):
        key = _tag_text(block, "Key")
        size = _tag_text(block, "Size")
        modified = _tag_text(block, "LastModified")
        if key is not None:
            entries.append(
                ObjectEntry(
                    key=key,
                    size=int(size) if size else 0,
                    last_modified=_parse_time(modified) if modified else None,
                )
            )
    truncated = (_tag_text(body, "IsTruncated") or "").lower() == "true"
    token = _tag_text(body, "NextContinuationToken")
    return entries, token if truncated and token else None


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
