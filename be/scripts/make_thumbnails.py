"""M36: write the missing 320 px thumbnails of stored images (free: ffmpeg only).

Jobs write a thumbnail next to every scene image, end frame, and character design they
make; versions made before M36 (and uploads) have none, and the media route serves their
full file instead. This lists them (a dry run by default) and, with `--apply`, writes
each one next to its image. Nothing else changes: no row, no status.

    uv run python -m scripts.make_thumbnails            # how many are missing
    uv run python -m scripts.make_thumbnails --apply    # write them
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy import select

from app.config import get_settings
from app.db.models.asset import CharacterDesignAsset, ImageAsset
from app.db.session import build_engine, build_sessionmaker
from app.logging_config import configure_logging
from app.media.thumbnails import make_thumbnail, thumbnail_path, write_thumbnail
from app.storage.local import LocalStorage
from app.storage.r2 import create_storage


async def missing_thumbnails(storage: LocalStorage, file_paths: Sequence[str]) -> list[str]:
    """The stored images whose file exists and whose thumbnail does not."""
    return [
        path
        for path in file_paths
        if await storage.exists(path) and not await storage.exists(thumbnail_path(path))
    ]


async def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="Write the missing thumbnails.")
    arguments = parser.parse_args(argv)
    settings = get_settings()
    configure_logging("WARNING")
    storage = create_storage(settings)
    engine = build_engine(settings.database_url)
    try:
        async with build_sessionmaker(engine)() as session:
            paths = [
                *(await session.scalars(select(ImageAsset.file_path))).all(),
                *(await session.scalars(select(CharacterDesignAsset.file_path))).all(),
            ]
        missing = await missing_thumbnails(storage, [path for path in paths if path])
        print(f"Images without a thumbnail: {len(missing)}")
        if not arguments.apply:
            return 0
        written = 0
        for path in missing:
            data = await storage.read_bytes(path)
            thumbnail = await make_thumbnail(data)
            if thumbnail is None:
                print(f"Skipped (ffmpeg could not read it): {path}")
                continue
            await write_thumbnail(storage, path, thumbnail)
            written += 1
        print(f"Thumbnails written: {written}")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
