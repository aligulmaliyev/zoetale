"""M49 (D): copy the media volume's files into the media bucket, once, before (and right
after) switching to `MEDIA_STORAGE=r2`. Free apart from R2's own writes.

Every file under `STORAGE_ROOT` except `tmp/` becomes the object `media/<its stored path>`,
the key the app reads it from with `MEDIA_STORAGE=r2`. A dry run by default: it lists what
it would copy, with counts and sizes. With `--apply` it uploads what is missing, each with
`If-None-Match: *`, so an object that is there is never replaced; a second run copies 0.
An object of another size under the same key is reported and left as it is (never
overwritten). Nothing is ever deleted, on the disk or in the bucket: emptying the volume is
a separate, manual step after the checks in prod (`docs/media-on-r2.md`).

It needs the `MEDIA_R2_*` settings (whatever `MEDIA_STORAGE` says), and reads the disk
where `STORAGE_ROOT` points. Exit code 0 when, at the end, every file is in the bucket
with its size; 1 otherwise.

    uv run python -m scripts.media_sync               # what would be copied
    uv run python -m scripts.media_sync --apply       # copy it
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings, get_settings
from app.errors import StorageError
from app.logging_config import configure_logging
from app.storage.local import TMP_DIR_NAME
from app.storage.r2 import MEDIA_PREFIX, R2MediaStorage, create_r2_storage, media_key

UPLOAD_CONCURRENCY = 8
_GB = 1024**3


@dataclass(frozen=True)
class LocalFile:
    relative_path: str
    size: int


@dataclass
class SyncPlan:
    """What a run finds (pure): files to copy, already there, and conflicts."""

    to_copy: list[LocalFile] = field(default_factory=list)
    present: list[LocalFile] = field(default_factory=list)
    # Same key, another size: never overwritten, listed for a person to look at.
    conflicts: list[tuple[LocalFile, int]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def bytes_to_copy(self) -> int:
        return sum(item.size for item in self.to_copy)


def plan_sync(local: Sequence[LocalFile], remote: dict[str, int]) -> SyncPlan:
    """Compare the disk's files with the bucket's `media/` objects (key -> size)."""
    plan = SyncPlan()
    for item in local:
        try:
            key = media_key(item.relative_path)
        except StorageError:
            plan.skipped.append(item.relative_path)
            continue
        size = remote.get(key)
        if size is None:
            plan.to_copy.append(item)
        elif size == item.size:
            plan.present.append(item)
        else:
            plan.conflicts.append((item, size))
    return plan


def is_copied(relative_path: str) -> bool:
    """Whether a stored path belongs in the bucket (pure): everything but `tmp/` and the
    hidden temp files of an atomic write that never finished (`.v1.png.<hex>.tmp`)."""
    parts = relative_path.split("/")
    if parts[0] == TMP_DIR_NAME:
        return False
    name = parts[-1]
    return not (name.startswith(".") and name.endswith(".tmp"))


def local_files(root: Path) -> list[LocalFile]:
    """Every regular file under `root` that belongs in the bucket (symlinks never)."""
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative_path = path.relative_to(root).as_posix()
        if is_copied(relative_path):
            files.append(LocalFile(relative_path, path.stat().st_size))
    return files


async def _remote_sizes(storage: R2MediaStorage) -> dict[str, int]:
    return {entry.key: entry.size for entry in await storage.objects.list_objects(MEDIA_PREFIX)}


def _media_storage(settings: Settings) -> R2MediaStorage:
    if not settings.is_media_r2_configured:
        raise SystemExit(
            "MEDIA_R2_ENDPOINT, MEDIA_R2_BUCKET, MEDIA_R2_ACCESS_KEY_ID, and "
            "MEDIA_R2_SECRET_ACCESS_KEY are needed (the media bucket and its token)."
        )
    return create_r2_storage(settings)


def _report(plan: SyncPlan, *, title: str) -> None:
    print(f"{title}:")
    print(f"  to copy:        {len(plan.to_copy)} files, {plan.bytes_to_copy / _GB:.2f} GB")
    print(f"  already there:  {len(plan.present)} files")
    print(f"  conflicts:      {len(plan.conflicts)} (same key, another size: never overwritten)")
    for item, size in plan.conflicts[:20]:
        print(f"    {item.relative_path}: {item.size} bytes here, {size} in the bucket")
    if plan.skipped:
        print(f"  skipped:        {len(plan.skipped)} (not a valid stored path)")
        for path in plan.skipped[:20]:
            print(f"    {path}")


async def _copy(storage: R2MediaStorage, items: Sequence[LocalFile]) -> list[str]:
    semaphore = asyncio.Semaphore(UPLOAD_CONCURRENCY)
    failed: list[str] = []
    done = 0

    async def copy(item: LocalFile) -> None:
        nonlocal done
        async with semaphore:
            try:
                await storage.upload_copy(storage.root / item.relative_path, item.relative_path)
            except StorageError as error:
                # The message names the path, never a URL (presigned queries are masked).
                failed.append(f"{item.relative_path}: {error.message}")
            done += 1
            if done % 200 == 0:
                print(f"  {done} / {len(items)}")

    await asyncio.gather(*(copy(item) for item in items))
    return failed


async def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="Upload the missing files.")
    arguments = parser.parse_args(argv)
    settings = get_settings()
    configure_logging("WARNING")
    storage = _media_storage(settings)
    root = storage.root
    if not root.is_dir():
        print(f"STORAGE_ROOT is not a directory: {root}")
        return 1

    files = await asyncio.to_thread(local_files, root)
    print(
        f"On disk ({root}, without tmp/): {len(files)} files, "
        f"{sum(item.size for item in files) / _GB:.2f} GB"
    )
    plan = plan_sync(files, await _remote_sizes(storage))
    _report(plan, title=f"Bucket {settings.media_r2_bucket}, prefix {MEDIA_PREFIX}")
    if not arguments.apply:
        print("Dry run: nothing was copied (add --apply).")
        return 0 if not plan.to_copy and not plan.conflicts else 1

    failed = await _copy(storage, plan.to_copy)
    for line in failed[:50]:
        print(f"  failed: {line}")
    # Check again from a fresh listing: counts and sizes, file by file.
    after = plan_sync(files, await _remote_sizes(storage))
    _report(after, title="After the copy")
    is_complete = not after.to_copy and not after.conflicts and not failed
    print("Every file is in the bucket with its size." if is_complete else "NOT complete.")
    return 0 if is_complete else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
