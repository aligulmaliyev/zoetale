"""M36: small JPEG thumbnails of stored images, for lists and cards.

A job that makes an image (scene images, end frames, character designs) also writes a
320 px wide JPEG next to it (`v{n}.thumb.jpg`), made from the image's bytes before its lock
is taken. The media route serves it with `?size=thumb` and falls back to the full file when
there is none (uploads, older versions); `scripts/make_thumbnails.py` writes the missing
ones. A thumbnail that fails is logged and skipped: it never fails the job.
"""

import logging
from pathlib import PurePosixPath

from app.media.ffmpeg import run_ffmpeg
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)

THUMBNAIL_WIDTH_PX = 320
THUMBNAIL_SUFFIX = ".thumb.jpg"
_TIMEOUT_SECONDS = 30.0


def thumbnail_path(relative_path: str) -> str:
    """Where the thumbnail of a stored image lives: next to it, `v3.jpg` -> `v3.thumb.jpg`."""
    path = PurePosixPath(relative_path)
    return str(path.with_name(path.stem + THUMBNAIL_SUFFIX))


def build_thumbnail_arguments(*, width_px: int = THUMBNAIL_WIDTH_PX) -> list[str]:
    """An image on stdin to a JPEG of `width_px` (never wider than the source) on stdout."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({width_px},iw)':-2",
        "-q:v",
        "4",
        "-f",
        "mjpeg",
        "pipe:1",
    ]


async def make_thumbnail(data: bytes) -> bytes | None:
    """The thumbnail's bytes, or None (logged) when ffmpeg could not make one."""
    try:
        thumbnail = await run_ffmpeg(
            build_thumbnail_arguments(), timeout_seconds=_TIMEOUT_SECONDS, input_bytes=data
        )
    except Exception:
        logger.warning("Could not make a thumbnail", exc_info=True)
        return None
    return thumbnail or None


async def write_thumbnail(
    storage: LocalStorage, relative_path: str, thumbnail: bytes | None
) -> None:
    """The image's thumbnail next to it (nothing when none was made)."""
    if thumbnail is not None:
        await storage.write_bytes(thumbnail_path(relative_path), thumbnail)
