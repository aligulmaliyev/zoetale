"""All media path building and file writes (CLAUDE.md §11).

Paths stored in the database are relative to STORAGE_ROOT and use `/` separators. Every
relative path is resolved through `LocalStorage.resolve`, which refuses paths that would
leave STORAGE_ROOT. Writes are atomic and never replace an existing file.
"""

import asyncio
import os
import re
import shutil
import uuid
import zipfile
from collections.abc import AsyncIterator, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from fastapi.responses import FileResponse
from starlette.responses import Response

from app.errors import NotFoundError, StorageError
from app.logging_config import current_job_id
from app.media.inputs import MediaInput

# M49: scratch space under STORAGE_ROOT (never published media): each job's work dir is
# `tmp/jobs/{name}/`.
TMP_DIR_NAME = "tmp"
JOBS_DIR = PurePosixPath(TMP_DIR_NAME, "jobs")
_WORKSPACE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,80}$")
# How many `workspace()` blocks use each work dir now (one process; asyncio, no threads).
_workspace_users: dict[Path, int] = {}
_FILE_CHUNK_BYTES = 64 * 1024

_EXTENSIONS_BY_MIME_TYPE = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
_MIME_TYPES_BY_EXTENSION = {
    extension: mime_type for mime_type, extension in _EXTENSIONS_BY_MIME_TYPE.items()
}


def extension_for_mime_type(mime_type: str) -> str:
    """`image/jpeg` -> `jpg`. Unknown types raise instead of guessing."""
    normalized = mime_type.split(";", 1)[0].strip().lower()
    try:
        return _EXTENSIONS_BY_MIME_TYPE[normalized]
    except KeyError:
        raise StorageError(
            f"Unsupported image type '{mime_type}'.", {"mime_type": mime_type}
        ) from None


def mime_type_for_path(relative_path: str) -> str:
    """The image mime type for a stored file, from its extension."""
    extension = PurePosixPath(relative_path).suffix.lstrip(".").lower()
    try:
        return _MIME_TYPES_BY_EXTENSION[extension]
    except KeyError:
        raise StorageError(
            f"Unknown image extension in '{relative_path}'.", {"path": relative_path}
        ) from None


def detect_image_mime_type(data: bytes) -> str | None:
    """The image type from the file's first bytes (magic bytes): PNG, JPEG, or WEBP.

    Never trusts a file name or a declared content type; None for anything else.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


_AUDIO_EXTENSIONS_BY_MIME_TYPE = {"audio/mpeg": "mp3", "audio/wav": "wav", "audio/mp4": "m4a"}
# ISO media brands of audio files (M4A, M4B, and the common generic ones).
_M4A_BRANDS = (b"M4A ", b"M4B ", b"mp42", b"isom", b"iso2", b"dash")


def detect_audio_mime_type(data: bytes) -> str | None:
    """MP3, WAV, or M4A from the file's first bytes (never a name or a declared type);
    None for anything else. Whether it really plays is checked later with ffprobe."""
    if data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _M4A_BRANDS:
        return "audio/mp4"
    return None


def music_track_path(
    series_id: uuid.UUID | None,
    track_id: uuid.UUID,
    mime_type: str,
    *,
    project_id: uuid.UUID | None = None,
) -> str:
    """A track of a series' (or a narration project's) music library (not versioned: one
    file per track)."""
    try:
        extension = _AUDIO_EXTENSIONS_BY_MIME_TYPE[mime_type]
    except KeyError:
        raise StorageError(
            f"Unsupported audio type '{mime_type}'.", {"mime_type": mime_type}
        ) from None
    if series_id is not None:
        owner_dir = _series_dir(series_id)
    elif project_id is not None:
        owner_dir = _project_dir(project_id)
    else:
        raise StorageError("A music track belongs to a series or a project.", {})
    return str(owner_dir / "music" / f"{track_id}.{extension}")


def user_dir_path(user_id: uuid.UUID) -> str:
    """A user's own files that belong to no series or project (voice samples)."""
    return str(PurePosixPath("users") / str(user_id))


def voice_sample_path(user_id: uuid.UUID, engine: str, language: str, voice: str) -> str:
    """A prebuilt voice speaking the fixed sample of a language, as one TTS engine made it."""
    return str(
        PurePosixPath(user_dir_path(user_id)) / "voice-samples" / engine / language / f"{voice}.mp3"
    )


def _project_dir(project_id: uuid.UUID) -> PurePosixPath:
    return PurePosixPath("projects", str(project_id))


def _series_dir(series_id: uuid.UUID) -> PurePosixPath:
    return PurePosixPath("series", str(series_id))


def series_dir_path(series_id: uuid.UUID) -> str:
    """Every file of a series: style images, character designs, voice previews."""
    return str(_series_dir(series_id))


def style_image_path(series_id: uuid.UUID, image_id: uuid.UUID, mime_type: str) -> str:
    extension = extension_for_mime_type(mime_type)
    return str(_series_dir(series_id) / "style" / f"{image_id}.{extension}")


def location_image_path(series_id: uuid.UUID, location_id: uuid.UUID, mime_type: str) -> str:
    """A location's reference image (not versioned: a new image is a new location)."""
    extension = extension_for_mime_type(mime_type)
    return str(_series_dir(series_id) / "locations" / f"{location_id}.{extension}")


def _character_dir(series_id: uuid.UUID, character_id: uuid.UUID) -> PurePosixPath:
    return _series_dir(series_id) / "characters" / str(character_id)


def character_design_path(
    series_id: uuid.UUID, character_id: uuid.UUID, view: str, version: int, mime_type: str
) -> str:
    extension = extension_for_mime_type(mime_type)
    return str(_character_dir(series_id, character_id) / view / f"v{version}.{extension}")


def character_photo_path(
    series_id: uuid.UUID, character_id: uuid.UUID, photo_id: uuid.UUID, mime_type: str
) -> str:
    """M29: a photo the user uploaded of a character, stored without metadata."""
    extension = extension_for_mime_type(mime_type)
    return str(_character_dir(series_id, character_id) / "photos" / f"{photo_id}.{extension}")


def voice_preview_path(series_id: uuid.UUID, character_id: uuid.UUID, job_id: uuid.UUID) -> str:
    """A voice sample (not a versioned asset): one file per preview job."""
    return str(_character_dir(series_id, character_id) / "previews" / f"{job_id}.mp3")


def voice_suggestion_sample_path(
    series_id: uuid.UUID, character_id: uuid.UUID, suggestion_id: uuid.UUID
) -> str:
    """The sample a suggested voice spoke (not versioned; deleted when discarded)."""
    return str(_character_dir(series_id, character_id) / "suggestions" / f"{suggestion_id}.mp3")


def designed_voice_sample_path(series_id: uuid.UUID, designed_voice_id: uuid.UUID) -> str:
    """The sample of a Voice Design candidate. Per series, not per character: the voice
    record (and its sample) outlives a deleted character."""
    return str(_series_dir(series_id) / "voices" / f"{designed_voice_id}.mp3")


def character_dir_path(series_id: uuid.UUID, character_id: uuid.UUID) -> str:
    """Every file of a character: design view versions and voice previews."""
    return str(_character_dir(series_id, character_id))


def image_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int, mime_type: str) -> str:
    extension = extension_for_mime_type(mime_type)
    return str(_project_dir(project_id) / "images" / str(scene_id) / f"v{version}.{extension}")


def audio_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    return str(_project_dir(project_id) / "audio" / str(scene_id) / f"v{version}.mp3")


def subtitle_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    return str(_project_dir(project_id) / "audio" / str(scene_id) / f"v{version}.srt")


def audio_words_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    """M28: the word timings of a scene audio version (when the engine gave them)."""
    return str(_project_dir(project_id) / "audio" / str(scene_id) / f"v{version}.words.json")


def line_audio_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, line_id: uuid.UUID, version: int
) -> str:
    return str(_line_dir(project_id, scene_id, line_id) / f"v{version}.mp3")


def line_subtitle_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, line_id: uuid.UUID, version: int
) -> str:
    return str(_line_dir(project_id, scene_id, line_id) / f"v{version}.srt")


def line_words_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, line_id: uuid.UUID, version: int
) -> str:
    """M28: the word timings of a line audio version (when the engine gave them)."""
    return str(_line_dir(project_id, scene_id, line_id) / f"v{version}.words.json")


def line_dir_path(project_id: uuid.UUID, scene_id: uuid.UUID, line_id: uuid.UUID) -> str:
    """Every audio version of a dialogue line (inside the scene's audio folder)."""
    return str(_line_dir(project_id, scene_id, line_id))


def _line_dir(project_id: uuid.UUID, scene_id: uuid.UUID, line_id: uuid.UUID) -> PurePosixPath:
    return _project_dir(project_id) / "audio" / str(scene_id) / "lines" / str(line_id)


def clip_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    """A scene's joined clip (video only)."""
    return str(_project_dir(project_id) / "clips" / str(scene_id) / f"v{version}.mp4")


def clip_upload_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    """The video a user uploaded for a clip version, as received (converted into `clip_path`)."""
    return str(_project_dir(project_id) / "clips" / str(scene_id) / f"v{version}.upload")


def clip_incoming_path(project_id: uuid.UUID, scene_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    """Where a clip upload is received before it becomes a version's upload."""
    return str(_project_dir(project_id) / "clips" / str(scene_id) / f"incoming-{upload_id}.part")


def clip_ambience_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    """The sound generated with a clip version (AAC), timed like its joined video."""
    return str(_project_dir(project_id) / "clips" / str(scene_id) / f"v{version}.ambience.m4a")


def clip_generated_ambience_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, version: int, job_id: uuid.UUID, extension: str
) -> str:
    """M31: a clip version's generated sound (foley), one file per `generate_ambience` job
    (`m4a`, AAC like every ambience; the provider's file is converted next to it)."""
    return str(
        _project_dir(project_id)
        / "clips"
        / str(scene_id)
        / f"v{version}"
        / "ambience"
        / f"{job_id}.{extension}"
    )


def clip_segment_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, version: int, segment_index: int
) -> str:
    """One downloaded segment of a clip version; its last frame sits next to it."""
    return str(
        _project_dir(project_id)
        / "clips"
        / str(scene_id)
        / f"v{version}"
        / f"segment-{segment_index}.mp4"
    )


def clip_driving_dir_path(project_id: uuid.UUID, scene_id: uuid.UUID, version: int) -> str:
    """Where a lip-sync clip version's driving audio is built and kept (M25)."""
    return str(_project_dir(project_id) / "clips" / str(scene_id) / f"v{version}" / "driving")


def thumbnail_path(project_id: uuid.UUID, job_id: uuid.UUID, mime_type: str) -> str:
    """A thumbnail of the project's video; each generation is a new file."""
    extension = extension_for_mime_type(mime_type)
    return str(_project_dir(project_id) / "thumbnails" / f"{job_id}.{extension}")


def short_path(project_id: uuid.UUID, short_id: uuid.UUID) -> str:
    """A vertical short cut from the project's render."""
    return str(_project_dir(project_id) / "shorts" / f"{short_id}.mp4")


def short_tmp_dir_path(project_id: uuid.UUID, short_id: uuid.UUID) -> str:
    """A short's scratch folder (its captions and the file being encoded)."""
    return str(_project_dir(project_id) / "shorts" / f"tmp-{short_id}")


def render_path(project_id: uuid.UUID, version: int) -> str:
    return str(_project_dir(project_id) / "renders" / f"v{version}.mp4")


def render_subtitle_path(project_id: uuid.UUID, version: int) -> str:
    """The merged SRT of a render version (kept whether or not it was burned in)."""
    return str(_project_dir(project_id) / "renders" / f"v{version}.srt")


def exports_dir_path(series_id: uuid.UUID) -> str:
    """The series' ZIP exports (temporary: deleted after EXPORT_MAX_AGE_HOURS)."""
    return str(_series_dir(series_id) / "exports")


def export_zip_path(series_id: uuid.UUID, job_id: uuid.UUID) -> str:
    return str(_series_dir(series_id) / "exports" / f"{job_id}.zip")


def _compilation_dir(series_id: uuid.UUID, compilation_id: uuid.UUID) -> PurePosixPath:
    return _series_dir(series_id) / "compilations" / str(compilation_id)


def compilation_render_path(series_id: uuid.UUID, compilation_id: uuid.UUID, version: int) -> str:
    return str(_compilation_dir(series_id, compilation_id) / f"v{version}.mp4")


def compilation_tmp_dir_path(series_id: uuid.UUID, compilation_id: uuid.UUID) -> str:
    """Scratch space of a compilation render (title cards, the output before it is saved)."""
    return str(_compilation_dir(series_id, compilation_id) / "tmp")


def compilation_dir_path(series_id: uuid.UUID, compilation_id: uuid.UUID) -> str:
    """Every render version of a compilation."""
    return str(_compilation_dir(series_id, compilation_id))


def tmp_dir_path(project_id: uuid.UUID) -> str:
    return str(_project_dir(project_id) / "tmp")


def scene_dir_paths(project_id: uuid.UUID, scene_id: uuid.UUID) -> list[str]:
    """Every folder holding a scene's media (all image, audio, and clip versions, line
    audio)."""
    project_dir = _project_dir(project_id)
    return [
        str(project_dir / "images" / str(scene_id)),
        str(project_dir / "audio" / str(scene_id)),
        str(project_dir / "clips" / str(scene_id)),
    ]


def project_dir_path(project_id: uuid.UUID) -> str:
    return str(_project_dir(project_id))


def is_workspace_in_use(path: Path) -> bool:
    """Whether a `workspace()` block of this process uses the work dir now."""
    return _workspace_users.get(path, 0) > 0


def scratch_file(work: Path, relative_path: str, suffix: str = "") -> Path:
    """Where a job writes the file it will publish at `relative_path`: inside its work
    dir, mirroring the stored layout (so two outputs of one job never meet); the parent
    is created."""
    target = work / "out" / (relative_path + suffix)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def content_disposition(filename: str, disposition_type: str = "attachment") -> str:
    """The `Content-Disposition` Starlette's FileResponse sends for `filename` (pure)."""
    quoted = quote(filename)
    if quoted != filename:
        return f"{disposition_type}; filename*=utf-8''{quoted}"
    return f'{disposition_type}; filename="{filename}"'


class LocalStorage:
    """Published media on the local disk under STORAGE_ROOT (M49: `MEDIA_STORAGE=local`),
    and the scratch space (`tmp/`) every storage uses. `R2MediaStorage` (`storage/r2.py`)
    keeps the scratch space and puts published media in R2."""

    # M49: whether published media live elsewhere (R2) than under `root`.
    is_remote = False

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @property
    def root(self) -> Path:
        return self._root

    # --- M49: scratch space and inputs (the same calls for every storage) ---------------

    def workspace_path(self, name: str) -> Path:
        """`tmp/jobs/{name}/` (absolute). `name` is a job id or `upload-{uuid}`."""
        if not _WORKSPACE_NAME.match(name):
            raise StorageError("Invalid work directory name.", {"name": name})
        return self._root / JOBS_DIR / name

    @property
    def workspaces_root(self) -> Path:
        return self._root / JOBS_DIR

    @asynccontextmanager
    async def workspace(self, name: str) -> AsyncIterator[Path]:
        """A job's scratch dir, `tmp/jobs/{name}/`: ffmpeg's outputs and intermediates live
        only here. Removed when the last block using it ends, on success and on failure;
        nested blocks of one job share it."""
        path = self.workspace_path(name)
        users = _workspace_users.get(path, 0)
        if users == 0:
            await asyncio.to_thread(path.mkdir, parents=True, exist_ok=True)
        _workspace_users[path] = users + 1
        try:
            yield path
        finally:
            remaining = _workspace_users[path] - 1
            if remaining:
                _workspace_users[path] = remaining
            else:
                del _workspace_users[path]
                await asyncio.to_thread(shutil.rmtree, path, True)

    async def reset_workspace(self, name: str) -> Path:
        """A work dir used across calls (a render: made, then published, then
        `remove_workspace`): emptied, or created."""
        path = self.workspace_path(name)
        await asyncio.to_thread(self._reset_dir, path)
        return path

    async def remove_workspace(self, name: str) -> None:
        path = self.workspace_path(name)
        if not _workspace_users.get(path):
            await asyncio.to_thread(shutil.rmtree, path, True)

    def job_workspace(self) -> AbstractAsyncContextManager[Path]:
        """The running job's work dir (`tmp/jobs/{job_id}/`; outside a job, e.g. the CLI or
        a test, a dir of its own, `run-{uuid}`)."""
        job_id = current_job_id()
        return self.workspace(job_id if job_id else f"run-{uuid.uuid4().hex}")

    def media_input(self, relative_path: str) -> MediaInput:
        """What ffmpeg / ffprobe read for a stored file: here its path (R2: a presigned
        URL), so inputs are never copied first."""
        return self.resolve(relative_path)

    async def fetch_to_tmp(self, relative_path: str, workspace: Path) -> Path:
        """A stored file as a local file, for the few uses that cannot read it over the
        network (`storage/media_access.py`, `FETCH_TO_TMP_ALLOWED`). Here the stored file
        itself (no copy); R2 downloads it into `workspace`."""
        path = self.resolve(relative_path)
        if not await asyncio.to_thread(path.is_file):
            raise StorageError("The stored file is missing.", {"path": relative_path})
        return path

    async def exists(self, relative_path: str) -> bool:
        return await asyncio.to_thread(self.resolve(relative_path).is_file)

    async def file_size(self, relative_path: str) -> int | None:
        path = self.resolve(relative_path)
        try:
            return (await asyncio.to_thread(path.stat)).st_size
        except OSError:
            return None

    async def iter_chunks(self, relative_path: str) -> AsyncIterator[bytes]:
        """A stored file's bytes in chunks (the ZIP export writes them without loading the
        whole file)."""
        path = self.resolve(relative_path)
        with path.open("rb") as file:
            while chunk := await asyncio.to_thread(file.read, _FILE_CHUNK_BYTES):
                yield chunk

    async def list_dir_files(self, relative_dir: str) -> list[str]:
        """The stored files directly inside a folder (relative paths, sorted)."""
        directory = self.resolve(relative_dir)

        def names() -> list[str]:
            if not directory.is_dir():
                return []
            return sorted(
                str(PurePosixPath(relative_dir) / entry.name)
                for entry in directory.iterdir()
                if entry.is_file()
            )

        return await asyncio.to_thread(names)

    async def write_into_zip(
        self, archive: zipfile.ZipFile, relative_path: str, arcname: str
    ) -> None:
        """Add a stored file to a ZIP being written (the series export)."""
        await asyncio.to_thread(archive.write, self.resolve(relative_path), arcname)

    async def list_dir_modified(self, relative_dir: str) -> list[tuple[str, datetime | None]]:
        """The stored files directly inside a folder with their modification times."""
        result: list[tuple[str, datetime | None]] = []
        for path in await self.list_dir_files(relative_dir):
            try:
                stat = await asyncio.to_thread(self.resolve(path).stat)
            except OSError:
                continue
            result.append((path, datetime.fromtimestamp(stat.st_mtime, tz=UTC)))
        return result

    def file_response(
        self,
        relative_path: str,
        *,
        media_type: str,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        """The response serving a stored file (Range supported). R2: a 302 to a presigned
        GET instead. The caller has checked who may read it."""
        return FileResponse(
            self.resolve(relative_path), media_type=media_type, headers=headers, filename=filename
        )

    async def total_bytes(self, relative_dirs: Iterable[str]) -> int:
        """M38 (M23): the bytes of every file under these folders, each inode once."""
        paths = [self.resolve(folder) for folder in relative_dirs]
        return await asyncio.to_thread(_total_bytes, paths)

    async def freed_bytes(self, relative_paths: Iterable[str], seen: set[Any]) -> int:
        """M38: what deleting these files and folders would free: files kept by another
        hard link are not counted, each inode once (also across calls sharing `seen`)."""
        paths = [self.resolve(path) for path in relative_paths]
        return await asyncio.to_thread(_freed_bytes, paths, seen)

    def resolve(self, relative_path: str) -> Path:
        """Absolute path for a stored relative path; raises if it would leave the root."""
        if not relative_path or PurePosixPath(relative_path).is_absolute():
            raise StorageError("Storage paths must be relative.", {"path": relative_path})
        resolved = (self._root / relative_path).resolve()
        if resolved == self._root or not resolved.is_relative_to(self._root):
            raise StorageError("Path is outside the storage root.", {"path": relative_path})
        return resolved

    async def write_bytes(self, relative_path: str, data: bytes) -> None:
        await asyncio.to_thread(self._write_new_file, self.resolve(relative_path), data)

    async def write_text(self, relative_path: str, text: str) -> None:
        await self.write_bytes(relative_path, text.encode("utf-8"))

    async def read_bytes(self, relative_path: str) -> bytes:
        path = self.resolve(relative_path)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except OSError as error:
            raise StorageError(f"Could not read file: {error}", {"path": relative_path}) from error

    async def move_into_place(self, source: Path, relative_path: str) -> None:
        """Atomically publish a finished file (e.g. a render in tmp/) under `relative_path`."""
        await asyncio.to_thread(self._link_new_file, source, self.resolve(relative_path))

    async def share_file(self, source_path: str, target_path: str) -> None:
        """Give another project the same finished file (a dubbed copy): a hard link, since
        published files are never overwritten; a copy when linking is not possible."""
        await asyncio.to_thread(
            self._share_file, self.resolve(source_path), self.resolve(target_path)
        )

    def _share_file(self, source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except FileExistsError:
            raise StorageError("File already exists.", {"path": str(target)}) from None
        except OSError:
            shutil.copy2(source, target)

    async def remove_orphan_file(self, relative_path: str) -> bool:
        """Delete a file a crashed job attempt left at exactly `relative_path`.

        The caller passes the expected path of an asset version whose row has no
        `file_path` yet, so no database row references the file. Returns True if a file
        was removed.
        """
        path = self.resolve(relative_path)
        try:
            await asyncio.to_thread(path.unlink)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise StorageError(
                f"Could not remove file: {error}", {"path": relative_path}
            ) from error
        return True

    async def remove_file(self, relative_path: str) -> None:
        """Delete one stored file (e.g. a removed style image); a missing file is fine."""
        path = self.resolve(relative_path)
        try:
            await asyncio.to_thread(path.unlink, True)
        except OSError as error:
            raise StorageError(
                f"Could not remove file: {error}", {"path": relative_path}
            ) from error

    async def reset_dir(self, relative_path: str) -> Path:
        """Empty (or create) a scratch directory and return its absolute path."""
        path = self.resolve(relative_path)
        await asyncio.to_thread(self._reset_dir, path)
        return path

    async def remove_dir(self, relative_path: str) -> None:
        path = self.resolve(relative_path)
        await asyncio.to_thread(shutil.rmtree, path, True)

    def _write_new_file(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            self._link_new_file(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def _link_new_file(self, source: Path, target: Path) -> None:
        """Hard-link `source` to `target`, then drop `source`.

        `os.link` fails if `target` exists, so a published file is never overwritten,
        and readers never see a partly written file.
        """
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except FileExistsError:
            raise StorageError(
                "File already exists; media files are never overwritten.",
                {"path": str(target.relative_to(self._root))},
            ) from None
        except OSError as error:
            raise StorageError(f"Could not write file: {error}") from error
        source.unlink(missing_ok=True)

    @staticmethod
    def _reset_dir(path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True)


def clip_review_frame_path(
    project_id: uuid.UUID, scene_id: uuid.UUID, version: int, frame_index: int
) -> str:
    """M33: one frame of a clip version that its check looked at (JPEG)."""
    return str(
        _project_dir(project_id)
        / "clips"
        / str(scene_id)
        / f"v{version}"
        / "review"
        / f"frame-{frame_index}.jpg"
    )


def _total_bytes(paths: list[Path]) -> int:
    seen: set[tuple[int, int]] = set()
    total = 0
    for path in paths:
        if not path.is_dir():
            continue
        for root, _, names in os.walk(path, followlinks=False):
            for name in names:
                try:
                    stat = (Path(root) / name).lstat()
                except OSError:
                    continue
                key = (stat.st_dev, stat.st_ino)
                if key in seen or not (Path(root) / name).is_file():
                    continue
                seen.add(key)
                total += stat.st_size
    return total


def missing_file_error(relative_path: str) -> NotFoundError:
    return NotFoundError("The file is missing.", {"path": relative_path})


def _freed_bytes(paths: list[Path], seen: set[Any]) -> int:
    total = 0
    for path in paths:
        if path.is_file() and not path.is_symlink():
            files: Iterable[Path] = [path]
        elif path.is_dir():
            files = (
                Path(root) / name
                for root, _, names in os.walk(path, followlinks=False)
                for name in names
            )
        else:
            continue
        for file in files:
            try:
                stat = file.lstat()
            except OSError:
                continue
            key = (stat.st_dev, stat.st_ino)
            if not file.is_file() or file.is_symlink() or stat.st_nlink != 1 or key in seen:
                continue
            seen.add(key)
            total += stat.st_size
    return total
