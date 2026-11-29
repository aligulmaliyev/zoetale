"""A character photo made ready for a job (M29): upright and without metadata.

Uploaded photos are stored without metadata but keep their EXIF orientation; the image
model and ffmpeg get them upright (explicit transforms, `build_photo_arguments`)."""

from app.db.models.character_photo import CharacterPhoto
from app.media.ffmpeg import build_photo_arguments, run_ffmpeg
from app.providers.base import GeneratedImage
from app.storage.local import LocalStorage

PHOTO_TIMEOUT_SECONDS = 60.0


async def upright_photo(
    photo: CharacterPhoto, storage: LocalStorage, *, frame: tuple[int, int] | None = None
) -> GeneratedImage:
    """The photo upright as a JPEG: a reference for the image model (at most 2048 px), or,
    with `frame`, fitted inside it on white (a main design as is)."""
    data = await storage.read_bytes(photo.file_path)
    output = await run_ffmpeg(
        build_photo_arguments(orientation=photo.orientation, frame=frame),
        timeout_seconds=PHOTO_TIMEOUT_SECONDS,
        input_bytes=data,
    )
    return GeneratedImage(data=output, mime_type="image/jpeg")
