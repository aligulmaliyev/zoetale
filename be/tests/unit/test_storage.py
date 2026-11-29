import uuid
from pathlib import Path

import pytest

from app.errors import StorageError
from app.storage.local import (
    LocalStorage,
    audio_path,
    extension_for_mime_type,
    image_path,
    mime_type_for_path,
    render_path,
    subtitle_path,
    tmp_dir_path,
)

PROJECT_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SCENE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")


def test_paths_follow_the_storage_layout() -> None:
    base = f"projects/{PROJECT_ID}"
    assert image_path(PROJECT_ID, SCENE_ID, 3, "image/jpeg") == f"{base}/images/{SCENE_ID}/v3.jpg"
    assert image_path(PROJECT_ID, SCENE_ID, 1, "image/png") == f"{base}/images/{SCENE_ID}/v1.png"
    assert audio_path(PROJECT_ID, SCENE_ID, 2) == f"{base}/audio/{SCENE_ID}/v2.mp3"
    assert subtitle_path(PROJECT_ID, SCENE_ID, 2) == f"{base}/audio/{SCENE_ID}/v2.srt"
    assert render_path(PROJECT_ID, 4) == f"{base}/renders/v4.mp4"
    assert tmp_dir_path(PROJECT_ID) == f"{base}/tmp"  # noqa: S108 - relative, not /tmp


@pytest.mark.parametrize(
    ("mime_type", "extension"),
    [("image/jpeg", "jpg"), ("image/png", "png"), ("IMAGE/PNG; charset=binary", "png")],
)
def test_extension_comes_from_mime_type(mime_type: str, extension: str) -> None:
    assert extension_for_mime_type(mime_type) == extension


def test_unknown_mime_type_is_rejected() -> None:
    with pytest.raises(StorageError):
        extension_for_mime_type("image/gif")


def test_mime_type_is_read_back_from_the_extension() -> None:
    assert mime_type_for_path("projects/p/images/s/v1.jpg") == "image/jpeg"
    with pytest.raises(StorageError):
        mime_type_for_path("projects/p/images/s/v1.bmp")


@pytest.mark.parametrize(
    "relative_path", ["../outside.txt", "projects/../../x", "/etc/passwd", "", "."]
)
def test_resolve_refuses_paths_outside_the_root(tmp_path: Path, relative_path: str) -> None:
    with pytest.raises(StorageError):
        LocalStorage(tmp_path).resolve(relative_path)


def test_resolve_refuses_symlinks_that_leave_the_root(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(StorageError):
        LocalStorage(root).resolve("link/file.txt")


async def test_write_is_atomic_and_never_overwrites(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.write_bytes("projects/p/audio/s/v1.mp3", b"first")

    with pytest.raises(StorageError, match="never overwritten"):
        await storage.write_bytes("projects/p/audio/s/v1.mp3", b"second")

    folder = tmp_path / "projects/p/audio/s"
    assert (folder / "v1.mp3").read_bytes() == b"first"
    assert [path.name for path in folder.iterdir()] == ["v1.mp3"]  # no temp files left
    assert await storage.read_bytes("projects/p/audio/s/v1.mp3") == b"first"


async def test_move_into_place_publishes_a_finished_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    scratch = await storage.reset_dir("projects/p/tmp")
    (scratch / "output.mp4").write_bytes(b"video")

    await storage.move_into_place(scratch / "output.mp4", "projects/p/renders/v1.mp4")
    await storage.remove_dir("projects/p/tmp")

    assert (tmp_path / "projects/p/renders/v1.mp4").read_bytes() == b"video"
    assert not scratch.exists()
