"""Strip metadata from uploaded photos (M29, pure: no ffmpeg, no decoding).

Photos of people, pets, and places carry EXIF (camera, time, GPS position), XMP, IPTC, and
text chunks. A character photo is stored only after `strip_metadata` removed them, in the
request, so nothing else ever reaches the disk. What stays is what the picture needs to
look the same: the pixels, colour profiles, transparency, and the EXIF orientation of a
JPEG (kept as a minimal EXIF holding that one tag, and returned, so jobs can make the
photo upright before using it).
"""

import struct
from dataclasses import dataclass

from app.errors import InvalidInputError

# JPEG markers kept besides the image data: APP0 (JFIF), APP2 (ICC profile), APP14 (Adobe).
_JPEG_KEPT_APP_MARKERS = frozenset({0xE0, 0xE2, 0xEE})
_JPEG_STANDALONE = frozenset({0x01, *range(0xD0, 0xD8)})
_EXIF_HEADER = b"Exif\x00\x00"
_ORIENTATION_TAG = 0x0112
# PNG: the critical chunks and the ones that change how pixels look; everything else (text,
# time, EXIF, unknown private chunks) is dropped.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_KEPT_CHUNKS = frozenset(
    {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT"}
)
# WEBP: the RIFF chunks that hold metadata, and their VP8X flag bits.
_WEBP_METADATA_CHUNKS = frozenset({b"EXIF", b"XMP "})
_VP8X_EXIF_FLAG = 0x08
_VP8X_XMP_FLAG = 0x04


@dataclass(frozen=True)
class CleanImage:
    data: bytes
    # The EXIF orientation (1 to 8; 1 = upright), from a JPEG's EXIF; 1 for other formats.
    orientation: int = 1


def _unreadable(kind: str) -> InvalidInputError:
    return InvalidInputError(f"The {kind} file could not be read; upload another picture.")


def strip_metadata(data: bytes, mime_type: str) -> CleanImage:
    """The same picture without metadata; 422 for a file whose structure does not parse."""
    if mime_type == "image/jpeg":
        return _strip_jpeg(data)
    if mime_type == "image/png":
        return CleanImage(_strip_png(data))
    if mime_type == "image/webp":
        return CleanImage(_strip_webp(data))
    raise InvalidInputError("A photo must be a PNG, JPEG, or WEBP file.")


# --- JPEG ------------------------------------------------------------------------------


def _strip_jpeg(data: bytes) -> CleanImage:
    if not data.startswith(b"\xff\xd8"):
        raise _unreadable("JPEG")
    kept: list[bytes] = []
    orientation = 1
    index = 2
    while True:
        if index + 4 > len(data) or data[index] != 0xFF:
            raise _unreadable("JPEG")
        marker = data[index + 1]
        if marker == 0xFF:  # fill byte before a marker
            index += 1
            continue
        if marker in _JPEG_STANDALONE:
            kept.append(data[index : index + 2])
            index += 2
            continue
        (length,) = struct.unpack(">H", data[index + 2 : index + 4])
        end = index + 2 + length
        if length < 2 or end > len(data):
            raise _unreadable("JPEG")
        segment = data[index:end]
        if marker == 0xDA:  # start of scan: the image data follows, up to the end
            kept.append(data[index:])
            break
        if marker == 0xE1 and segment[4:10] == _EXIF_HEADER:
            orientation = _exif_orientation(segment[10:]) or orientation
        is_app = 0xE0 <= marker <= 0xEF
        if marker != 0xFE and (not is_app or marker in _JPEG_KEPT_APP_MARKERS):
            kept.append(segment)
        index = end
    # The minimal EXIF goes after SOI and a JFIF APP0, where readers look for it.
    position = 1 if kept and kept[0][1] == 0xE0 else 0
    if orientation != 1:
        kept.insert(position, _minimal_exif(orientation))
    return CleanImage(b"\xff\xd8" + b"".join(kept), orientation)


def _exif_orientation(tiff: bytes) -> int | None:
    """The orientation tag of IFD0, or None when absent or malformed."""
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return None
    order = "<" if tiff[:2] == b"II" else ">"
    (offset,) = struct.unpack(order + "I", tiff[4:8])
    if offset + 2 > len(tiff):
        return None
    (count,) = struct.unpack(order + "H", tiff[offset : offset + 2])
    for entry in range(count):
        start = offset + 2 + entry * 12
        if start + 12 > len(tiff):
            return None
        tag, kind, _ = struct.unpack(order + "HHI", tiff[start : start + 8])
        if tag == _ORIENTATION_TAG and kind == 3:
            (value,) = struct.unpack(order + "H", tiff[start + 8 : start + 10])
            return value if 1 <= value <= 8 else None
    return None


def _minimal_exif(orientation: int) -> bytes:
    """An APP1 EXIF segment holding only the orientation (big-endian TIFF, one IFD0 entry)."""
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8)
    tiff += struct.pack(">H", 1)
    tiff += struct.pack(">HHIHH", _ORIENTATION_TAG, 3, 1, orientation, 0)
    tiff += struct.pack(">I", 0)
    body = _EXIF_HEADER + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


# --- PNG -------------------------------------------------------------------------------


def _strip_png(data: bytes) -> bytes:
    if not data.startswith(_PNG_SIGNATURE):
        raise _unreadable("PNG")
    kept = [_PNG_SIGNATURE]
    index = len(_PNG_SIGNATURE)
    while index < len(data):
        if index + 12 > len(data):
            raise _unreadable("PNG")
        (length,) = struct.unpack(">I", data[index : index + 4])
        kind = data[index + 4 : index + 8]
        end = index + 12 + length
        if end > len(data):
            raise _unreadable("PNG")
        if kind in _PNG_KEPT_CHUNKS:
            kept.append(data[index:end])
        index = end
        if kind == b"IEND":
            break
    if kept[-1][4:8] != b"IEND":
        raise _unreadable("PNG")
    return b"".join(kept)


# --- WEBP ------------------------------------------------------------------------------


def _strip_webp(data: bytes) -> bytes:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise _unreadable("WEBP")
    chunks: list[bytes] = []
    index = 12
    while index < len(data):
        if index + 8 > len(data):
            raise _unreadable("WEBP")
        kind = data[index : index + 4]
        (size,) = struct.unpack("<I", data[index + 4 : index + 8])
        end = index + 8 + size + (size & 1)
        if index + 8 + size > len(data):
            raise _unreadable("WEBP")
        chunk = data[index : min(end, len(data))]
        if kind == b"VP8X" and size >= 1:
            flags = chunk[8] & ~(_VP8X_EXIF_FLAG | _VP8X_XMP_FLAG)
            chunk = chunk[:8] + bytes([flags]) + chunk[9:]
        if kind not in _WEBP_METADATA_CHUNKS:
            chunks.append(chunk)
        index = end
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body
