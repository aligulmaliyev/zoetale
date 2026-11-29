import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, cast

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    CompilationRenderAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.character import Character
from app.db.models.compilation import Compilation
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.errors import NotFoundError
from app.media.thumbnails import thumbnail_path
from app.services.ownership import is_visible
from app.services.state_machine import Asset
from app.storage.local import LocalStorage, mime_type_for_path

AssetType = Literal[
    "images",
    "audio",
    "renders",
    "character-designs",
    "line-audio",
    "clips",
    "compilation-renders",
]
FileKind = Literal["media", "subtitle", "ambience", "review_frame"]

DOWNLOAD_NAME_MAX_CHARS = 80
# Characters that are unsafe in a header or a file name on some system.
_UNSAFE_NAME_CHARACTERS = re.compile(r'["\'\\/:*?<>|;`]')
_WHITESPACE = re.compile(r"\s+")

_MODELS: dict[AssetType, type[Asset]] = {
    "images": ImageAsset,
    "audio": AudioAsset,
    "renders": RenderAsset,
    "character-designs": CharacterDesignAsset,
    "line-audio": LineAudioAsset,
    "clips": VideoClipAsset,
    "compilation-renders": CompilationRenderAsset,
}


@dataclass(frozen=True)
class MediaFile:
    # M49: the stored relative path (served by `LocalStorage.file_response`).
    relative_path: str
    media_type: str
    download_name: str


def safe_file_stem(title: str, *, fallback: str = "video") -> str:
    """A title made safe for a header or a file name, e.g. `My trip!` -> `My-trip!`.

    Removes control characters (CR, LF, ...), quotes, backslashes and other characters
    that are unsafe in a header or a file name; keeps letters of any script. At most
    `DOWNLOAD_NAME_MAX_CHARS`; `fallback` when nothing usable is left.
    """
    text = unicodedata.normalize("NFC", title)
    text = "".join(
        " " if unicodedata.category(character).startswith(("C", "Z")) else character
        for character in text
    )
    text = _UNSAFE_NAME_CHARACTERS.sub(" ", text)
    stem = _WHITESPACE.sub("-", text.strip())[:DOWNLOAD_NAME_MAX_CHARS].strip("-. ")
    return stem or fallback


def download_file_name(title: str, version: int, *, extension: str = "mp4") -> str:
    """A safe download name from a project title, e.g. `My-trip-v3.mp4`
    (`safe_file_stem` rules); `video-v{version}.{extension}` when nothing usable is left."""
    return f"{safe_file_stem(title)}-v{version}.{extension}"


def media_url(asset_type: AssetType, asset: Asset, *, kind: FileKind = "media") -> str | None:
    """URL of an asset's file, relative to the API base; None until the file exists.

    The version is part of the URL so the browser never shows a cached older file. A
    generated sound (M31) can replace a clip version's ambience: its file is named after
    its job, which the URL carries too.
    """
    relative_path = _file_of(asset, kind)
    if relative_path is None:
        return None
    suffix = f"&kind={kind}" if kind != "media" else ""
    if kind == "ambience" and "/ambience/" in relative_path:
        suffix += f"&sound={PurePosixPath(relative_path).stem}"
    return f"/assets/{asset_type}/{asset.id}/file?v={asset.version}{suffix}"


def review_frame_url(clip: VideoClipAsset, frame: int) -> str:
    """M33: a frame the clip check looked at."""
    return f"/assets/clips/{clip.id}/file?v={clip.version}&kind=review_frame&frame={frame}"


def _review_frame_of(asset: Asset, frame: int) -> str | None:
    if not isinstance(asset, VideoClipAsset):
        return None
    frames = (asset.review or {}).get("frames", [])
    return str(frames[frame]["file_path"]) if 0 <= frame < len(frames) else None


async def _owner_of(session: AsyncSession, asset: Asset) -> uuid.UUID:
    """The user an asset belongs to, through its root (a project, or a series)."""
    statement: Select[uuid.UUID]
    if isinstance(asset, ImageAsset | AudioAsset | VideoClipAsset):
        statement = (
            select(Project.owner_id)
            .join(Scene, Scene.project_id == Project.id)
            .where(Scene.id == asset.scene_id)
        )
    elif isinstance(asset, LineAudioAsset):
        statement = (
            select(Project.owner_id)
            .join(Scene, Scene.project_id == Project.id)
            .join(DialogueLine, DialogueLine.scene_id == Scene.id)
            .where(DialogueLine.id == asset.line_id)
        )
    elif isinstance(asset, RenderAsset):
        statement = select(Project.owner_id).where(Project.id == asset.project_id)
    elif isinstance(asset, CharacterDesignAsset):
        statement = (
            select(Series.owner_id)
            .join(Character, Character.series_id == Series.id)
            .where(Character.id == asset.character_id)
        )
    else:
        statement = (
            select(Series.owner_id)
            .join(Compilation, Compilation.series_id == Series.id)
            .where(Compilation.id == asset.compilation_id)
        )
    owner_id = await session.scalar(statement)
    if owner_id is None:
        raise NotFoundError("Asset not found.", {"asset_id": str(asset.id)})
    return owner_id


def _file_of(asset: Asset, kind: FileKind) -> str | None:
    """The stored path of an asset's file of one kind (None when it has none)."""
    if kind == "subtitle":
        return (
            asset.subtitle_path
            if isinstance(asset, AudioAsset | LineAudioAsset | RenderAsset)
            else None
        )
    if kind == "ambience":
        return asset.ambience_path if isinstance(asset, VideoClipAsset) else None
    return asset.file_path


async def get_media_file(
    session: AsyncSession,
    storage: LocalStorage,
    asset_type: AssetType,
    asset_id: uuid.UUID,
    kind: FileKind,
    frame: int = 0,
    *,
    is_thumbnail: bool = False,
) -> MediaFile:
    asset = cast(Asset | None, await session.get(_MODELS[asset_type], asset_id))
    if asset is None or not is_visible(await _owner_of(session, asset)):
        raise NotFoundError("Asset not found.", {"asset_id": str(asset_id)})

    if kind == "subtitle":
        subtitles = _file_of(asset, kind)
        if subtitles is None:
            raise NotFoundError("The asset has no subtitles.", {"asset_id": str(asset_id)})
        relative_path, media_type = subtitles, "application/x-subrip"
    elif kind == "review_frame":
        review_frame = _review_frame_of(asset, frame)
        if review_frame is None:
            raise NotFoundError("The clip has no such checked frame.", {"asset_id": str(asset_id)})
        relative_path, media_type = review_frame, "image/jpeg"
    elif kind == "ambience":
        ambience = _file_of(asset, kind)
        if ambience is None:
            raise NotFoundError("The asset has no ambience.", {"asset_id": str(asset_id)})
        relative_path, media_type = ambience, "audio/mp4"
    else:
        if asset.file_path is None:
            raise NotFoundError("The asset has no file yet.", {"asset_id": str(asset_id)})
        relative_path = asset.file_path
        media_type = _media_type(asset, relative_path)
        if is_thumbnail and isinstance(asset, ImageAsset | CharacterDesignAsset):
            # M36: the small JPEG when the job made one; the full image otherwise.
            small = thumbnail_path(relative_path)
            if await storage.exists(small):
                relative_path, media_type = small, "image/jpeg"

    # M49: in R2 a missing object answers 404 itself; a HEAD per request is not worth it.
    if not storage.is_remote and not await storage.exists(relative_path):
        raise NotFoundError("The asset's file is missing.", {"asset_id": str(asset_id)})
    return MediaFile(
        relative_path=relative_path,
        media_type=media_type,
        download_name=await _download_name(session, asset, PurePosixPath(relative_path)),
    )


async def _download_name(session: AsyncSession, asset: Asset, path: PurePosixPath) -> str:
    """Renders are named after their project's (compilation's) title; other files keep
    their own name."""
    title: str | None = None
    if isinstance(asset, RenderAsset):
        project = await session.get(Project, asset.project_id)
        title = project.title if project is not None else ""
    elif isinstance(asset, CompilationRenderAsset):
        compilation = await session.get(Compilation, asset.compilation_id)
        title = compilation.title if compilation is not None else ""
    if title is None:
        return path.name
    return download_file_name(title, asset.version, extension=path.suffix.lstrip("."))


def _media_type(asset: Asset, relative_path: str) -> str:
    if isinstance(asset, ImageAsset | CharacterDesignAsset):
        return mime_type_for_path(relative_path)
    if isinstance(asset, AudioAsset | LineAudioAsset):
        return "audio/mpeg"
    return "video/mp4"
