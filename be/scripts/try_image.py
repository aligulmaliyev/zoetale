"""Manual try-out: generate one image with the provider chosen by IMAGE_PROVIDER.

Run from backend/:  uv run python -m scripts.try_image "a red fox in snow" --aspect-ratio 9:16
Optionally pass --reference path/to/image.png for character consistency.
Writes the image to <STORAGE_ROOT>/tmp/.
"""

import argparse
import asyncio
import mimetypes
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.logging_config import configure_logging
from app.providers.base import GeneratedImage
from app.providers.factory import create_image_provider


def _output_path(storage_root: Path, suffix: str) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    output_dir = storage_root / "tmp"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"try_image_{timestamp}{suffix}"


def _load_reference(path: Path) -> GeneratedImage:
    mime_type, _ = mimetypes.guess_type(path.name)
    if mime_type is None or not mime_type.startswith("image/"):
        raise SystemExit(f"Cannot tell the image type of {path}")
    return GeneratedImage(data=path.read_bytes(), mime_type=mime_type)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt")
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default="16:9")
    parser.add_argument("--reference", type=Path, default=None)
    arguments = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    provider = create_image_provider(settings, settings.gemini_api_key)
    reference_image = _load_reference(arguments.reference) if arguments.reference else None
    image = await provider.generate_image(
        prompt=arguments.prompt,
        aspect_ratio=arguments.aspect_ratio,
        reference_image=reference_image,
    )

    suffix = mimetypes.guess_extension(image.mime_type) or ".bin"
    output_path = _output_path(settings.storage_root, suffix)
    output_path.write_bytes(image.data)
    print(f"{image.mime_type}, {len(image.data)} bytes -> {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
