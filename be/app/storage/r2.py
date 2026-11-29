"""M49: published media in a private R2 bucket (`MEDIA_STORAGE=r2`).

Object key = `media/` + the stored relative path (`media/projects/{id}/images/{scene}/v3.jpg`),
so database rows keep the same paths as with local storage. Scratch space (`tmp/jobs/...`)
stays on the local disk under STORAGE_ROOT (inherited from `LocalStorage`).

- Writes never overwrite: one PUT with `If-None-Match: *` (`S3ObjectStorage.put_new`).
- `share_file` is a server-side copy inside the bucket; the bytes never reach the server.
- ffmpeg / ffprobe read inputs as presigned GET URLs (`media_input`); nothing is
  downloaded first, except the few listed uses of `fetch_to_tmp`.
- Deletes list the folder's prefix (always ending in `/`) and delete only keys under it.
- Files are served as a 302 to a presigned GET (`file_response`).
"""

import asyncio
import hashlib
import logging
import zipfile
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import UTC, datetime
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
from pydantic import SecretStr
from starlette.responses import RedirectResponse, Response

from app.config import Settings
from app.errors import ProviderError, StorageError
from app.media.inputs import MediaInput
from app.providers.object_storage import (
    OBJECT_STORAGE_MAX_ATTEMPTS,
    OBJECT_STORAGE_RETRY_BASE_DELAY_SECONDS,
    ObjectExistsError,
    S3ObjectStorage,
)
from app.storage.local import LocalStorage, content_disposition

logger = logging.getLogger(__name__)

MEDIA_PREFIX = "media/"
# How long an input URL handed to ffmpeg stays valid: longer than any job runs.
MEDIA_INPUT_TTL_SECONDS = 2 * 3600
# Deletes of one folder run this many at once.
DELETE_CONCURRENCY = 16
MEDIA_HTTP_TIMEOUT_SECONDS = 120.0
_READ_CHUNK_BYTES = 1024 * 1024
_CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".mp4": "video/mp4",
    ".srt": "application/x-subrip",
    ".json": "application/json",
    ".zip": "application/zip",
}


def media_key(relative_path: str) -> str:
    """`projects/a/v1.mp4` -> `media/projects/a/v1.mp4` (pure). Refuses anything that is
    not a plain relative path (absolute, `..`, `.`, empty parts), as `resolve` does."""
    if not relative_path or relative_path.startswith("/") or "\\" in relative_path:
        raise StorageError("Storage paths must be relative.", {"path": relative_path})
    parts = relative_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise StorageError("Path is outside the storage root.", {"path": relative_path})
    return MEDIA_PREFIX + relative_path


def media_prefix(relative_dir: str) -> str:
    """The key prefix of a stored folder, always ending in `/` (pure): deleting
    `projects/ab` must never touch `projects/abc/...`."""
    return media_key(relative_dir.rstrip("/")) + "/"


def content_type_for(relative_path: str) -> str:
    return _CONTENT_TYPES.get(
        PurePosixPath(relative_path).suffix.lower(), "application/octet-stream"
    )


def _md5_of_file(path: Path) -> tuple[str, int]:
    digest = hashlib.md5(usedforsecurity=False)
    size = 0
    with path.open("rb") as file:
        while chunk := file.read(_READ_CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _file_body(path: Path) -> Callable[[], AsyncIterator[bytes]]:
    async def chunks() -> AsyncIterator[bytes]:
        with path.open("rb") as file:
            while chunk := await asyncio.to_thread(file.read, _READ_CHUNK_BYTES):
                yield chunk

    return chunks


def _failed(action: str, error: ProviderError, details: dict[str, object]) -> StorageError:
    return StorageError(f"Could not {action}: {error.message}", details)


class R2MediaStorage(LocalStorage):
    is_remote = True

    def __init__(
        self,
        root: Path,
        objects: S3ObjectStorage,
        *,
        serve_ttl_seconds: int,
        input_ttl_seconds: int = MEDIA_INPUT_TTL_SECONDS,
    ) -> None:
        super().__init__(root)
        self._objects = objects
        self._serve_ttl_seconds = serve_ttl_seconds
        self._input_ttl_seconds = input_ttl_seconds

    @property
    def objects(self) -> S3ObjectStorage:
        return self._objects

    # --- Writes ----------------------------------------------------------------------------

    async def write_bytes(self, relative_path: str, data: bytes) -> None:
        key = media_key(relative_path)
        md5_hex = hashlib.md5(data, usedforsecurity=False).hexdigest()
        await self._put_new(relative_path, key, size=len(data), md5_hex=md5_hex, body=lambda: data)

    async def move_into_place(self, source: Path, relative_path: str) -> None:
        """Upload a finished local file (from a job's work dir), then remove it. The file
        is published only once the upload succeeded."""
        await self.upload_copy(source, relative_path)
        await asyncio.to_thread(source.unlink, True)

    async def upload_copy(self, source: Path, relative_path: str) -> None:
        """Upload a local file as `relative_path` and keep the local file (the one-time copy
        of a volume's files, `scripts/media_sync.py`); never overwrites an object."""
        key = media_key(relative_path)
        try:
            md5_hex, size = await asyncio.to_thread(_md5_of_file, source)
        except OSError as error:
            raise StorageError(f"Could not read file: {error}") from error
        await self._put_new(relative_path, key, size=size, md5_hex=md5_hex, body=_file_body(source))

    async def _put_new(
        self,
        relative_path: str,
        key: str,
        *,
        size: int,
        md5_hex: str,
        body: Callable[[], bytes | AsyncIterator[bytes]],
    ) -> None:
        try:
            await self._objects.put_new(
                key,
                content_type=content_type_for(relative_path),
                size=size,
                md5_hex=md5_hex,
                body=body,
            )
        except ObjectExistsError:
            raise StorageError(
                "File already exists; media files are never overwritten.",
                {"path": relative_path},
            ) from None
        except ProviderError as error:
            raise _failed("write file", error, {"path": relative_path}) from None

    async def share_file(self, source_path: str, target_path: str) -> None:
        """A server-side copy: the target must not exist yet (never overwritten)."""
        source_key, target_key = media_key(source_path), media_key(target_path)
        try:
            if await self._objects.head(target_key) is not None:
                raise StorageError("File already exists.", {"path": target_path})
            await self._objects.copy(source_key, target_key)
        except ProviderError as error:
            raise _failed("copy file", error, {"path": target_path}) from None

    # --- Reads -----------------------------------------------------------------------------

    async def read_bytes(self, relative_path: str) -> bytes:
        try:
            data = await self._objects.get(media_key(relative_path))
        except ProviderError as error:
            raise _failed("read file", error, {"path": relative_path}) from None
        if data is None:
            raise StorageError("Could not read file: it does not exist.", {"path": relative_path})
        return data

    def media_input(self, relative_path: str) -> MediaInput:
        return self._objects.presign_get(
            media_key(relative_path), ttl_seconds=self._input_ttl_seconds
        )

    async def fetch_to_tmp(self, relative_path: str, workspace: Path) -> Path:
        """Download into the job's work dir (atomic: `.part`, then renamed). Two jobs never
        share a work dir, so two downloads of one file never meet."""
        target = workspace / "inputs" / relative_path
        if await asyncio.to_thread(target.is_file):
            return target
        await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
        try:
            found = await self._objects.download_to(media_key(relative_path), target)
        except ProviderError as error:
            raise _failed("read file", error, {"path": relative_path}) from None
        if not found:
            raise StorageError("The stored file is missing.", {"path": relative_path})
        return target

    async def exists(self, relative_path: str) -> bool:
        return await self.file_size(relative_path) is not None

    async def file_size(self, relative_path: str) -> int | None:
        try:
            info = await self._objects.head(media_key(relative_path))
        except ProviderError as error:
            raise _failed("look up file", error, {"path": relative_path}) from None
        return info.size if info is not None else None

    async def iter_chunks(self, relative_path: str) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._objects.iter_object(media_key(relative_path)):
                yield chunk
        except ProviderError as error:
            raise _failed("read file", error, {"path": relative_path}) from None

    async def list_dir_files(self, relative_dir: str) -> list[str]:
        prefix = media_prefix(relative_dir)
        entries = await self._list(prefix)
        return sorted(
            entry.key.removeprefix(MEDIA_PREFIX)
            for entry in entries
            if "/" not in entry.key.removeprefix(prefix)
        )

    async def write_into_zip(
        self, archive: zipfile.ZipFile, relative_path: str, arcname: str
    ) -> None:
        """Stream the object into the ZIP in chunks (never the whole file in memory, never
        a copy on disk first)."""
        info = zipfile.ZipInfo(arcname, date_time=datetime.now(UTC).timetuple()[:6])
        info.compress_type = zipfile.ZIP_STORED
        with archive.open(info, "w", force_zip64=True) as handle:
            async for chunk in self.iter_chunks(relative_path):
                await asyncio.to_thread(handle.write, chunk)

    async def list_dir_modified(self, relative_dir: str) -> list[tuple[str, datetime | None]]:
        prefix = media_prefix(relative_dir)
        return sorted(
            (entry.key.removeprefix(MEDIA_PREFIX), entry.last_modified)
            for entry in await self._list(prefix)
            if "/" not in entry.key.removeprefix(prefix)
        )

    async def total_bytes(self, relative_dirs: Iterable[str]) -> int:
        total = 0
        for relative_dir in relative_dirs:
            total += sum(entry.size for entry in await self._list(media_prefix(relative_dir)))
        return total

    async def freed_bytes(self, relative_paths: Iterable[str], seen: set[Any]) -> int:
        """Every object is its own copy in R2 (no hard links): its size, each key once."""
        total = 0
        for relative_path in relative_paths:
            entries = await self._list(media_prefix(relative_path))
            size = await self.file_size(relative_path)
            keys = [(entry.key, entry.size) for entry in entries]
            if size is not None:
                keys.append((media_key(relative_path), size))
            for key, entry_size in keys:
                if key not in seen:
                    seen.add(key)
                    total += entry_size
        return total

    async def _list(self, prefix: str) -> list[Any]:
        if not prefix.startswith(MEDIA_PREFIX):
            raise StorageError("Only media objects are listed.", {"prefix": prefix})
        try:
            return list(await self._objects.list_objects(prefix))
        except ProviderError as error:
            raise _failed("list files", error, {"prefix": prefix}) from None

    # --- Serving ---------------------------------------------------------------------------

    def file_response(
        self,
        relative_path: str,
        *,
        media_type: str,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        """302 to a presigned GET (R2 answers Range requests itself). The signing time is
        rounded down to a third of the TTL, so one file keeps one URL for a while (the
        browser's cache of it works), and the redirect may be cached for that third: it
        always points at a URL valid for at least another third."""
        window = max(1, self._serve_ttl_seconds // 3)
        now = self._objects.now()
        signed_at = datetime.fromtimestamp(int(now.timestamp()) // window * window, tz=UTC)
        query = {"response-content-type": media_type}
        if filename is not None:
            query["response-content-disposition"] = content_disposition(filename)
        url = self._objects.presign_get(
            media_key(relative_path),
            ttl_seconds=self._serve_ttl_seconds,
            now=signed_at,
            query=query,
        )
        return RedirectResponse(
            url, status_code=302, headers={"Cache-Control": f"private, max-age={window}"}
        )

    # --- Deletes ---------------------------------------------------------------------------

    async def remove_orphan_file(self, relative_path: str) -> bool:
        key = media_key(relative_path)
        try:
            if await self._objects.head(key) is None:
                return False
            await self._objects.delete(key)
        except ProviderError as error:
            raise _failed("remove file", error, {"path": relative_path}) from None
        return True

    async def remove_file(self, relative_path: str) -> None:
        try:
            await self._objects.delete(media_key(relative_path))
        except ProviderError as error:
            raise _failed("remove file", error, {"path": relative_path}) from None

    async def remove_dir(self, relative_path: str) -> None:
        """Every object under the folder (and nothing else)."""
        prefix = media_prefix(relative_path)
        entries = await self._list(prefix)
        keys = [entry.key for entry in entries if entry.key.startswith(prefix)]
        semaphore = asyncio.Semaphore(DELETE_CONCURRENCY)

        async def delete(key: str) -> None:
            async with semaphore:
                await self._objects.delete(key)

        try:
            await asyncio.gather(*(delete(key) for key in keys))
        except ProviderError as error:
            raise _failed("remove files", error, {"path": relative_path}) from None

    async def reset_dir(self, relative_path: str) -> Path:
        raise StorageError(
            "Stored folders are not scratch space; use a job's work dir.", {"path": relative_path}
        )


@cache
def _shared_http_client() -> httpx.AsyncClient:
    """One connection pool for every media request of the process."""
    return httpx.AsyncClient(limits=httpx.Limits(max_connections=64, max_keepalive_connections=32))


def create_storage(settings: Settings) -> LocalStorage:
    """M49: the only place the media storage is picked (`MEDIA_STORAGE`)."""
    if settings.media_storage == "r2":
        return create_r2_storage(settings)
    return LocalStorage(settings.storage_root)


def create_r2_storage(settings: Settings) -> R2MediaStorage:
    """The media bucket whatever `MEDIA_STORAGE` says (the one-time copy needs it before the
    switch); one instance, one connection pool, per configuration."""
    return _r2_storage(
        str(settings.storage_root),
        settings.media_r2_endpoint,
        settings.media_r2_bucket,
        settings.media_r2_access_key_id,
        settings.media_r2_secret_access_key.get_secret_value(),
        settings.media_presign_ttl_seconds,
    )


@cache
def _r2_storage(
    root: str, endpoint: str, bucket: str, access_key_id: str, secret: str, ttl_seconds: int
) -> R2MediaStorage:
    objects = S3ObjectStorage(
        endpoint=endpoint,
        bucket=bucket,
        access_key_id=access_key_id,
        secret_access_key=SecretStr(secret),
        presign_ttl_seconds=ttl_seconds,
        timeout_seconds=MEDIA_HTTP_TIMEOUT_SECONDS,
        max_attempts=OBJECT_STORAGE_MAX_ATTEMPTS,
        retry_base_delay_seconds=OBJECT_STORAGE_RETRY_BASE_DELAY_SECONDS,
        http_client=_shared_http_client(),
    )
    return R2MediaStorage(Path(root), objects, serve_ttl_seconds=ttl_seconds)
