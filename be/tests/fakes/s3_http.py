"""M49: a fake S3 / R2 bucket over real HTTP on 127.0.0.1 (stdlib `http.server` in a thread),
so ffmpeg and ffprobe can read its presigned GET URLs exactly as they read R2's.

It keeps objects in memory and answers what `S3ObjectStorage` sends for media: PUT (with
`If-None-Match: *`, and CopyObject with `x-amz-copy-source`), GET (with `Range`, and
ListObjectsV2 on the bucket), HEAD, DELETE. Signatures are not verified; every request must
carry one (`X-Amz-Signature`), and every request line is kept (`requests`) so tests can
check what was sent. `fail_puts` makes the next PUTs answer 500; `lose_put_answers` stores
the object but drops the connection before answering (a lost answer).
"""

import hashlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlsplit
from xml.sax.saxutils import escape

import httpx

if TYPE_CHECKING:
    from app.storage.r2 import R2MediaStorage


@dataclass
class StoredObject:
    data: bytes
    content_type: str
    modified: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def etag(self) -> str:
        return hashlib.md5(self.data, usedforsecurity=False).hexdigest()


@dataclass
class FakeBucket:
    name: str
    objects: dict[str, StoredObject] = field(default_factory=dict)
    requests: list[tuple[str, str]] = field(default_factory=list)
    fail_puts: int = 0
    lose_put_answers: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def key_list(self, prefix: str = "") -> list[str]:
        with self.lock:
            return sorted(key for key in self.objects if key.startswith(prefix))

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        with self.lock:
            self.objects[key] = StoredObject(data=data, content_type=content_type)


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    # --- helpers ------------------------------------------------------------------------

    def _target(self) -> tuple[str, dict[str, list[str]]]:
        parts = urlsplit(self.path)
        bucket = self.server.bucket
        path = unquote(parts.path)
        prefix = f"/{bucket.name}/"
        key = path[len(prefix) :] if path.startswith(prefix) else ""
        return key, parse_qs(parts.query)

    def _answer(
        self,
        status: int,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        *,
        send_body: bool = True,
    ) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if send_body and body:
            self.wfile.write(body)

    def _signed(self, query: dict[str, list[str]]) -> bool:
        return "X-Amz-Signature" in query

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    # --- methods ------------------------------------------------------------------------

    def do_PUT(self) -> None:
        key, query = self._target()
        bucket = self.server.bucket
        bucket.requests.append(("PUT", key))
        body = self._read_body()
        if not self._signed(query) or not key:
            self._answer(403)
            return
        source = self.headers.get("x-amz-copy-source")
        with bucket.lock:
            if bucket.fail_puts > 0:
                bucket.fail_puts -= 1
                failing = True
            else:
                failing = False
        if failing:
            self._answer(500, b"<Error><Code>InternalError</Code></Error>")
            return
        if source is not None:
            source_key = unquote(source).lstrip("/").split("/", 1)[1]
            with bucket.lock:
                found = bucket.objects.get(source_key)
                if found is None:
                    missing = True
                else:
                    missing = False
                    bucket.objects[key] = StoredObject(found.data, found.content_type)
            if missing:
                self._answer(404, b"<Error><Code>NoSuchKey</Code></Error>")
                return
            self._answer(200, b"<CopyObjectResult><ETag>x</ETag></CopyObjectResult>")
            return
        with bucket.lock:
            if self.headers.get("If-None-Match") == "*" and key in bucket.objects:
                exists = True
            else:
                exists = False
                bucket.objects[key] = StoredObject(
                    body, self.headers.get("Content-Type") or "application/octet-stream"
                )
            lose = not exists and bucket.lose_put_answers > 0
            if lose:
                bucket.lose_put_answers -= 1
        if exists:
            self._answer(412, b"<Error><Code>PreconditionFailed</Code></Error>")
            return
        if lose:
            self.close_connection = True
            self.connection.shutdown(2)
            return
        self._answer(200, headers={"ETag": f'"{bucket.objects[key].etag}"'})

    def do_HEAD(self) -> None:
        self._get(send_body=False)

    def do_GET(self) -> None:
        self._get(send_body=True)

    def _get(self, *, send_body: bool) -> None:
        key, query = self._target()
        bucket = self.server.bucket
        bucket.requests.append(("HEAD" if not send_body else "GET", key))
        if not self._signed(query):
            self._answer(403, send_body=send_body)
            return
        if not key and query.get("list-type") == ["2"]:
            self._list(query)
            return
        with bucket.lock:
            found = bucket.objects.get(key)
        if found is None:
            self._answer(404, b"<Error><Code>NoSuchKey</Code></Error>", send_body=send_body)
            return
        data = found.data
        content_type = (query.get("response-content-type") or [found.content_type])[0]
        headers = {
            "Content-Type": content_type,
            "ETag": f'"{found.etag}"',
            "Accept-Ranges": "bytes",
            "Last-Modified": format_datetime(found.modified, usegmt=True),
        }
        disposition = query.get("response-content-disposition")
        if disposition:
            headers["Content-Disposition"] = disposition[0]
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            start_text, _, end_text = range_header[6:].partition("-")
            start = int(start_text) if start_text else max(0, len(data) - int(end_text))
            end = int(end_text) if end_text and start_text else len(data) - 1
            end = min(end, len(data) - 1)
            if start >= len(data):
                self._answer(416, send_body=send_body)
                return
            headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
            self._answer(206, data[start : end + 1], headers, send_body=send_body)
            return
        self._answer(200, data, headers, send_body=send_body)

    def _list(self, query: dict[str, list[str]]) -> None:
        bucket = self.server.bucket
        prefix = (query.get("prefix") or [""])[0]
        limit = int((query.get("max-keys") or ["1000"])[0])
        after = (query.get("continuation-token") or [""])[0]
        keys = [key for key in bucket.key_list(prefix) if key > after]
        page, rest = keys[:limit], keys[limit:]
        with bucket.lock:
            contents = "".join(
                f"<Contents><Key>{escape(key)}</Key><Size>{len(bucket.objects[key].data)}</Size>"
                f"<LastModified>{bucket.objects[key].modified.isoformat()}</LastModified>"
                "</Contents>"
                for key in page
                if key in bucket.objects
            )
        token = f"<NextContinuationToken>{escape(page[-1])}</NextContinuationToken>" if rest else ""
        body = (
            "<ListBucketResult>"
            f"<IsTruncated>{'true' if rest else 'false'}</IsTruncated>{contents}{token}"
            "</ListBucketResult>"
        ).encode()
        self._answer(200, body, {"Content-Type": "application/xml"})

    def do_DELETE(self) -> None:
        key, query = self._target()
        bucket = self.server.bucket
        bucket.requests.append(("DELETE", key))
        if not self._signed(query):
            self._answer(403)
            return
        with bucket.lock:
            bucket.objects.pop(key, None)
        self._answer(204)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, bucket: FakeBucket) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.bucket = bucket


@dataclass(frozen=True)
class RunningBucket:
    bucket: FakeBucket
    endpoint: str


@contextmanager
def fake_s3_server(bucket_name: str = "zoetale-test-media") -> Iterator[RunningBucket]:
    """A fake bucket served on a free local port for the block."""
    bucket = FakeBucket(name=bucket_name)
    server = _Server(bucket)
    thread = threading.Thread(target=server.serve_forever, name="fake-s3", daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield RunningBucket(bucket=bucket, endpoint=f"http://{host!s}:{port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def r2_media_storage(
    running: RunningBucket, root: Path, *, http_client: httpx.AsyncClient
) -> "R2MediaStorage":
    """`R2MediaStorage` on the fake bucket: quick retries, the given client."""
    from pydantic import SecretStr

    from app.providers.object_storage import S3ObjectStorage
    from app.storage.r2 import R2MediaStorage

    objects = S3ObjectStorage(
        endpoint=running.endpoint,
        bucket=running.bucket.name,
        access_key_id="AKIDFAKEMEDIA",
        secret_access_key=SecretStr("fake-media-secret-key-0123456789"),
        presign_ttl_seconds=900,
        timeout_seconds=10.0,
        max_attempts=3,
        http_client=http_client,
        retry_base_delay_seconds=0.01,
    )
    return R2MediaStorage(root, objects, serve_ttl_seconds=900)
