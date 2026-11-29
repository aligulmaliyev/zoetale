"""M29: uploaded photos lose their metadata (GPS, camera, text) before they are stored."""

import shutil
import struct
import zlib

import pytest

from app.errors import InvalidInputError
from app.media.ffmpeg import build_photo_arguments, run_ffmpeg
from app.media.image_metadata import strip_metadata
from tests.fakes.providers import tiny_png

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

GPS_MARKER = b"GPSMARKER"
COMMENT = b"secret note"
IPTC = b"Photoshop 3.0\x00"
XMP = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>XMPMARKER</x:xmpmeta>"


def _segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def _exif(orientation: int) -> bytes:
    """Little-endian EXIF: the orientation and a GPS IFD with a marker string after it."""
    tiff = b"II*\x00" + struct.pack("<I", 8)
    entries = [(0x0112, 3, 1, orientation), (0x8825, 4, 1, 8 + 2 + 2 * 12 + 4)]
    ifd = struct.pack("<H", len(entries))
    ifd += b"".join(struct.pack("<HHII", *entry) for entry in entries) + struct.pack("<I", 0)
    gps = struct.pack("<H", 1) + struct.pack("<HHI4s", 1, 2, 2, b"N\x00\x00\x00")
    gps += struct.pack("<I", 0)
    return b"Exif\x00\x00" + tiff + ifd + gps + GPS_MARKER


async def _jpeg(width: int, height: int) -> bytes:
    return await run_ffmpeg(
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=red:s={width}x{height}",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "pipe:1",
        ],
        timeout_seconds=30,
    )


def _with_metadata(jpeg: bytes, orientation: int) -> bytes:
    metadata = (
        _segment(0xE1, _exif(orientation))
        + _segment(0xE1, XMP)
        + _segment(0xED, IPTC)
        + _segment(0xFE, COMMENT)
    )
    return jpeg[:2] + metadata + jpeg[2:]


async def _size(image: bytes) -> tuple[int, int]:
    """Width and height after making it upright, decoded by ffmpeg (so it still decodes)."""
    clean = strip_metadata(image, "image/jpeg")
    upright = await run_ffmpeg(
        build_photo_arguments(orientation=clean.orientation), timeout_seconds=30, input_bytes=image
    )
    start = upright.index(b"\xff\xc0")
    height, width = struct.unpack(">HH", upright[start + 5 : start + 9])
    return width, height


@requires_ffmpeg
async def test_a_jpeg_loses_gps_xmp_iptc_and_comments_but_keeps_its_orientation() -> None:
    photo = _with_metadata(await _jpeg(40, 20), orientation=6)

    clean = strip_metadata(photo, "image/jpeg")

    for secret in (GPS_MARKER, COMMENT, b"XMPMARKER", b"Photoshop"):
        assert secret in photo
        assert secret not in clean.data
    assert clean.orientation == 6
    # Only the minimal EXIF (orientation) is left, and the picture still decodes upright.
    assert clean.data.count(b"Exif\x00\x00") == 1
    assert await _size(clean.data) == (20, 40)


@requires_ffmpeg
async def test_an_upright_jpeg_keeps_no_exif_at_all() -> None:
    clean = strip_metadata(_with_metadata(await _jpeg(40, 20), orientation=1), "image/jpeg")

    assert clean.orientation == 1
    assert b"Exif" not in clean.data
    assert await _size(clean.data) == (40, 20)


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def test_a_png_loses_its_text_time_and_exif_chunks_and_keeps_its_pixels() -> None:
    png = tiny_png()
    iend = png.index(b"IEND") - 4
    noisy = (
        png[:iend]
        + _png_chunk(b"tEXt", b"Comment\x00" + COMMENT)
        + _png_chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00XMPMARKER")
        + _png_chunk(b"eXIf", _exif(1)[6:])
        + _png_chunk(b"tIME", b"\x07\xea\x0b\x12\x0c\x00\x00")
        + png[iend:]
    )

    clean = strip_metadata(noisy, "image/png")

    assert clean.data == png
    assert clean.orientation == 1


def _riff_chunk(kind: bytes, data: bytes) -> bytes:
    return kind + struct.pack("<I", len(data)) + data + (b"\x00" if len(data) % 2 else b"")


def test_a_webp_loses_exif_and_xmp_and_its_flags_say_so() -> None:
    flags = 0x10 | 0x08 | 0x04  # alpha, EXIF, XMP
    vp8x = bytes([flags, 0, 0, 0]) + (1).to_bytes(3, "little") + (1).to_bytes(3, "little")
    chunks = (
        _riff_chunk(b"VP8X", vp8x)
        + _riff_chunk(b"VP8L", b"\x2f\x00\x00\x00\x00")  # odd size: padded
        + _riff_chunk(b"EXIF", _exif(6)[6:])
        + _riff_chunk(b"XMP ", XMP)
    )
    webp = b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WEBP" + chunks

    clean = strip_metadata(webp, "image/webp").data

    assert GPS_MARKER not in clean and b"XMPMARKER" not in clean
    assert struct.unpack("<I", clean[4:8])[0] == len(clean) - 8
    assert clean[20] == 0x10  # only the alpha flag is left
    assert clean.endswith(_riff_chunk(b"VP8L", b"\x2f\x00\x00\x00\x00"))


@pytest.mark.parametrize(
    ("data", "mime_type"),
    [
        (b"\xff\xd8\xff\xe1\x00", "image/jpeg"),
        (tiny_png()[:-6], "image/png"),
        (b"RIFF\x10\x00\x00\x00WEBPVP8X\xff\x00\x00\x00", "image/webp"),
        (tiny_png(), "image/gif"),
    ],
)
def test_a_file_that_does_not_parse_is_refused(data: bytes, mime_type: str) -> None:
    with pytest.raises(InvalidInputError):
        strip_metadata(data, mime_type)
