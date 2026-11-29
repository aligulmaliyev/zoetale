"""Masks that route each voice of a lip-sync clip to its character (M26). Pure functions.

InfiniteTalk multi gets one mask per voice and a background mask last
(`ref_target_masks`): each voice moves only the lips inside its mask. The masks come from the
character boxes on the scene image (`image_assets.character_regions`, [ymin, xmin, ymax,
xmax] in 0-1000), each grown by a margin so a turning head stays inside, drawn white on black
at the image's own size: the worker scales them exactly like the image (same centre crop), so
they stay aligned with the frame. The background is everything outside every box. Where two
grown boxes overlap, both masks cover it (the model gives such a token to the first voice).
"""

import math
from collections.abc import Sequence
from pathlib import Path

from app.providers.base import REGION_SCALE

MASK_MIME_TYPE = "image/png"
# Each box grows by this share of its own size on every side, and at least by this many
# thousandths of the frame.
BOX_MARGIN_RATIO = 0.1
BOX_MIN_MARGIN = 20

type Box = tuple[int, int, int, int]  # ymin, xmin, ymax, xmax; 0-1000


def expanded_box(box: Sequence[int]) -> Box:
    """The box grown by the margin, kept inside the frame."""
    ymin, xmin, ymax, xmax = (int(value) for value in box)
    grow_y = max(BOX_MIN_MARGIN, round((ymax - ymin) * BOX_MARGIN_RATIO))
    grow_x = max(BOX_MIN_MARGIN, round((xmax - xmin) * BOX_MARGIN_RATIO))
    return (
        max(0, ymin - grow_y),
        max(0, xmin - grow_x),
        min(REGION_SCALE, ymax + grow_y),
        min(REGION_SCALE, xmax + grow_x),
    )


def pixel_rect(box: Box, width: int, height: int) -> tuple[int, int, int, int]:
    """The box in pixels of a `width` x `height` image: x, y, w, h (at least 1 x 1), every
    pixel the box touches included."""
    ymin, xmin, ymax, xmax = box
    left = xmin * width // REGION_SCALE
    top = ymin * height // REGION_SCALE
    right = min(width, math.ceil(xmax * width / REGION_SCALE))
    bottom = min(height, math.ceil(ymax * height / REGION_SCALE))
    return left, top, max(1, right - left), max(1, bottom - top)


def build_mask_arguments(
    *,
    width: int,
    height: int,
    boxes: Sequence[Box],
    is_background: bool,
    output_path: Path,
) -> list[str]:
    """ffmpeg arguments for one grayscale PNG mask: the boxes white on black, or (the
    background) black boxes on white."""
    if width <= 0 or height <= 0:
        raise ValueError("A mask has a positive size.")
    base, paint = ("white", "black") if is_background else ("black", "white")
    draws = []
    for box in boxes:
        left, top, box_width, box_height = pixel_rect(box, width, height)
        draws.append(f"drawbox=x={left}:y={top}:w={box_width}:h={box_height}:color={paint}:t=fill")
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={base}:s={width}x{height}:d=1",
        "-vf",
        ",".join([*draws, "format=gray"]),
        "-frames:v",
        "1",
        str(output_path),
    ]
