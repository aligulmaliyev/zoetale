"""M38: "Free up space": old versions nobody needs, deleted on the user's confirmation (the
M23 cleanup; the one exception to "nothing is overwritten").

A *slot* holds the versions of one thing: a scene's images of one kind, a scene's audio, a
line's audio, a scene's clips, a project's renders, a character's versions of one view, a
compilation's renders. A non-current version with a file may go unless it is protected:

1. it is the current version of its slot;
2. it has the highest version number of its slot (numbers are never reused, so a cached
   `?v=` media URL can never show a deleted file's copy);
3. in work in progress (a project not `completed`; series work always): it is the newest
   non-current version of its slot (what "Restore" brings back after an unwanted
   regenerate), or its slot's current version is `generating` or `draft` (a restore or "Use
   this version again" may still need it);
4. its id is in any version's `reference_snapshot` (an edit's source, a clip's start image,
   an end frame's base, lip-sync driving audio, design views a scene image was drawn with)
   or in a copy's `library_snapshot`, or a short was cut from it;
5. it is a render in a compilation render's `render_snapshot`, or it belongs to a project
   in a compilation;
6. its project or series (or the series of its episode) has a queued or running job.

A completed project's render inputs are its current versions (rule 1). Deleting removes the
row (its operations go with it) and its files: the file, thumbnail, subtitles, word timings,
a clip's ambience and `v{n}/` folder.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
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
from app.db.models.compilation import Compilation, CompilationEpisode
from app.db.models.dialogue_line import DialogueLine
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.db.models.short import ShortVideo
from app.media.thumbnails import thumbnail_path
from app.schemas.deletion import (
    CleanupAssetType,
    CleanupGroup,
    CleanupList,
    CleanupRef,
    CleanupResult,
    CleanupVersion,
)
from app.services import storage_usage
from app.services.deletion_service import freed_bytes
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.storage.local import LocalStorage

_MODELS: dict[CleanupAssetType, Any] = {
    "images": ImageAsset,
    "audio": AudioAsset,
    "line-audio": LineAudioAsset,
    "clips": VideoClipAsset,
    "renders": RenderAsset,
    "character-designs": CharacterDesignAsset,
    "compilation-renders": CompilationRenderAsset,
}
_KEEP_FOR_RESTORE = (ContentStatus.generating, ContentStatus.draft)
# A clip's paths: its file, its ambience, its `v{n}/` folder (segments, driving audio, sounds).
_CLIP_FOLDER_INDEX = 2


@dataclass(frozen=True)
class _Version:
    asset_type: CleanupAssetType
    id: uuid.UUID
    slot: tuple[object, ...]
    version: int
    is_current: bool
    status: ContentStatus
    created_at: datetime
    paths: tuple[str | None, ...]
    owner_type: str
    owner_id: uuid.UUID
    owner_title: str
    is_in_progress: bool
    scene_number: int | None = None
    line_number: int | None = None
    image_kind: str | None = None
    character_name: str | None = None
    view: str | None = None
    compilation_title: str | None = None


def _image_paths(file_path: str | None) -> tuple[str | None, ...]:
    return (file_path, thumbnail_path(file_path) if file_path else None)


def _clip_paths(asset: VideoClipAsset) -> tuple[str | None, ...]:
    folder = (
        str(PurePosixPath(asset.file_path).parent / f"v{asset.version}")
        if asset.file_path
        else None
    )
    return (asset.file_path, asset.ambience_path, folder)


async def _versions(session: AsyncSession, owner_id: uuid.UUID) -> list[_Version]:
    """Every version of the user's work, with its slot and the files it holds."""
    found: list[_Version] = []
    in_progress = Project.stage != ProjectStage.completed
    scene_rows = (
        select(Scene.id, Scene.position, Project.id, Project.title, in_progress)
        .join(Project, Project.id == Scene.project_id)
        .where(Project.owner_id == owner_id)
    )
    scenes = {row[0]: row[1:] for row in (await session.execute(scene_rows)).all()}

    def scene_version(
        asset_type: CleanupAssetType,
        asset: Any,
        slot: tuple[object, ...],
        paths: tuple[str | None, ...],
        **extra: Any,
    ) -> _Version:
        position, project_id, title, is_in_progress = scenes[asset.scene_id]
        return _Version(
            asset_type=asset_type,
            id=asset.id,
            slot=slot,
            version=asset.version,
            is_current=asset.is_current,
            status=asset.status,
            created_at=asset.created_at,
            paths=paths,
            owner_type="project",
            owner_id=project_id,
            owner_title=title,
            is_in_progress=bool(is_in_progress),
            scene_number=position + 1,
            **extra,
        )

    scene_ids = list(scenes)
    for image in await session.scalars(
        select(ImageAsset).where(ImageAsset.scene_id.in_(scene_ids))
    ):
        found.append(
            scene_version(
                "images",
                image,
                ("images", image.scene_id, image.kind),
                _image_paths(image.file_path),
                image_kind=image.kind.value,
            )
        )
    for audio in await session.scalars(
        select(AudioAsset).where(AudioAsset.scene_id.in_(scene_ids))
    ):
        found.append(
            scene_version(
                "audio",
                audio,
                ("audio", audio.scene_id),
                (audio.file_path, audio.subtitle_path, audio.words_path),
            )
        )
    for clip in await session.scalars(
        select(VideoClipAsset).where(VideoClipAsset.scene_id.in_(scene_ids))
    ):
        found.append(scene_version("clips", clip, ("clips", clip.scene_id), _clip_paths(clip)))
    line_rows = await session.execute(
        select(LineAudioAsset, DialogueLine.scene_id, DialogueLine.position)
        .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
        .where(DialogueLine.scene_id.in_(scene_ids))
    )
    for line_audio, scene_id, line_position in line_rows.all():
        position, project_id, title, is_in_progress = scenes[scene_id]
        found.append(
            _Version(
                asset_type="line-audio",
                id=line_audio.id,
                slot=("line-audio", line_audio.line_id),
                version=line_audio.version,
                is_current=line_audio.is_current,
                status=line_audio.status,
                created_at=line_audio.created_at,
                paths=(line_audio.file_path, line_audio.subtitle_path, line_audio.words_path),
                owner_type="project",
                owner_id=project_id,
                owner_title=title,
                is_in_progress=bool(is_in_progress),
                scene_number=position + 1,
                line_number=line_position + 1,
            )
        )
    render_rows = await session.execute(
        select(RenderAsset, Project.title, in_progress)
        .join(Project, Project.id == RenderAsset.project_id)
        .where(Project.owner_id == owner_id)
    )
    for render, title, is_in_progress in render_rows.all():
        found.append(
            _Version(
                asset_type="renders",
                id=render.id,
                slot=("renders", render.project_id),
                version=render.version,
                is_current=render.is_current,
                status=render.status,
                created_at=render.created_at,
                paths=(render.file_path, render.subtitle_path),
                owner_type="project",
                owner_id=render.project_id,
                owner_title=title,
                is_in_progress=bool(is_in_progress),
            )
        )
    design_rows = await session.execute(
        select(CharacterDesignAsset, Character.name, Series.id, Series.title)
        .join(Character, Character.id == CharacterDesignAsset.character_id)
        .join(Series, Series.id == Character.series_id)
        .where(Series.owner_id == owner_id)
    )
    for design, name, series_id, series_title in design_rows.all():
        found.append(
            _Version(
                asset_type="character-designs",
                id=design.id,
                slot=("character-designs", design.character_id, design.view),
                version=design.version,
                is_current=design.is_current,
                status=design.status,
                created_at=design.created_at,
                paths=_image_paths(design.file_path),
                owner_type="series",
                owner_id=series_id,
                owner_title=series_title,
                is_in_progress=True,
                character_name=name,
                view=design.view.value,
            )
        )
    compilation_rows = await session.execute(
        select(CompilationRenderAsset, Compilation.title, Series.id, Series.title)
        .join(Compilation, Compilation.id == CompilationRenderAsset.compilation_id)
        .join(Series, Series.id == Compilation.series_id)
        .where(Series.owner_id == owner_id)
    )
    for compilation_render, compilation_title, series_id, series_title in compilation_rows.all():
        found.append(
            _Version(
                asset_type="compilation-renders",
                id=compilation_render.id,
                slot=("compilation-renders", compilation_render.compilation_id),
                version=compilation_render.version,
                is_current=compilation_render.is_current,
                status=compilation_render.status,
                created_at=compilation_render.created_at,
                paths=(compilation_render.file_path,),
                owner_type="series",
                owner_id=series_id,
                owner_title=series_title,
                is_in_progress=True,
                compilation_title=compilation_title,
            )
        )
    return found


def _ids_in(value: object, into: set[uuid.UUID]) -> None:
    """Every uuid a snapshot names (any `...id` key, at any depth)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and key.endswith("id"):
                with suppress(ValueError):
                    into.add(uuid.UUID(item))
            else:
                _ids_in(item, into)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                with suppress(ValueError):
                    into.add(uuid.UUID(item))
            else:
                _ids_in(item, into)


async def _referenced_ids(session: AsyncSession, owner_id: uuid.UUID) -> set[uuid.UUID]:
    """Rules 4 and 5: ids named by any snapshot of the user's work, and shorts' renders."""
    referenced: set[uuid.UUID] = set()
    project_ids = select(Project.id).where(Project.owner_id == owner_id)
    scene_ids = select(Scene.id).where(Scene.project_id.in_(project_ids))
    series_ids = select(Series.id).where(Series.owner_id == owner_id)
    for statement in (
        select(ImageAsset.reference_snapshot).where(ImageAsset.scene_id.in_(scene_ids)),
        select(VideoClipAsset.reference_snapshot).where(VideoClipAsset.scene_id.in_(scene_ids)),
        select(CharacterDesignAsset.reference_snapshot)
        .join(Character, Character.id == CharacterDesignAsset.character_id)
        .where(Character.series_id.in_(series_ids)),
        select(Character.library_snapshot).where(Character.series_id.in_(series_ids)),
        select(CompilationRenderAsset.render_snapshot)
        .join(Compilation, Compilation.id == CompilationRenderAsset.compilation_id)
        .where(Compilation.series_id.in_(series_ids)),
    ):
        for snapshot in await session.scalars(statement):
            _ids_in(snapshot, referenced)
    referenced.update(
        render_id
        for render_id in await session.scalars(
            select(ShortVideo.render_id).where(ShortVideo.project_id.in_(project_ids))
        )
        if render_id is not None
    )
    return referenced


async def _busy_owners(session: AsyncSession, owner_id: uuid.UUID) -> set[uuid.UUID]:
    """Rules 5 and 6: projects in a compilation, and projects and series with a queued or
    running job (a series job also holds its episodes)."""
    active = await session.execute(
        select(Job.project_id, Job.series_id).where(
            Job.owner_id == owner_id, Job.status.in_(ACTIVE_JOB_STATUSES)
        )
    )
    busy: set[uuid.UUID] = set()
    busy_series: set[uuid.UUID] = set()
    for project_id, series_id in active.all():
        if project_id is not None:
            busy.add(project_id)
        if series_id is not None:
            busy_series.add(series_id)
    busy |= busy_series
    if busy_series:
        busy.update(
            await session.scalars(select(Project.id).where(Project.series_id.in_(busy_series)))
        )
    busy.update(
        await session.scalars(
            select(CompilationEpisode.project_id)
            .join(Project, Project.id == CompilationEpisode.project_id)
            .where(Project.owner_id == owner_id)
        )
    )
    return busy


def deletable(
    versions: Iterable[_Version], referenced: set[uuid.UUID], busy: set[uuid.UUID]
) -> list[_Version]:
    """The versions no rule protects (pure)."""
    by_slot: dict[tuple[object, ...], list[_Version]] = defaultdict(list)
    for version in versions:
        by_slot[version.slot].append(version)
    result: list[_Version] = []
    for slot_versions in by_slot.values():
        highest = max(item.version for item in slot_versions)
        current = next((item for item in slot_versions if item.is_current), None)
        older = sorted(
            (item for item in slot_versions if not item.is_current),
            key=lambda item: item.version,
            reverse=True,
        )
        for index, item in enumerate(older):
            if item.version == highest or item.paths[0] is None:
                continue
            if item.is_in_progress and (
                index == 0 or (current is not None and current.status in _KEEP_FOR_RESTORE)
            ):
                continue
            if item.id in referenced or item.owner_id in busy:
                continue
            result.append(item)
    return result


async def _candidates(session: AsyncSession, owner_id: uuid.UUID) -> list[_Version]:
    versions = await _versions(session, owner_id)
    referenced = await _referenced_ids(session, owner_id)
    busy = await _busy_owners(session, owner_id)
    return deletable(versions, referenced, busy)


async def list_cleanup(
    session: AsyncSession, owner_id: uuid.UUID, *, storage: LocalStorage
) -> CleanupList:
    """The old versions that may go, grouped by project or series, with their sizes."""
    seen: set[tuple[int, int]] = set()
    groups: dict[uuid.UUID, CleanupGroup] = {}
    for item in sorted(
        await _candidates(session, owner_id),
        key=lambda item: (item.owner_title.lower(), item.asset_type, item.slot, item.version),
    ):
        size = await freed_bytes(storage, item.paths, seen)
        group = groups.setdefault(
            item.owner_id,
            CleanupGroup(
                owner_type="project" if item.owner_type == "project" else "series",
                owner_id=item.owner_id,
                title=item.owner_title,
                versions=[],
                bytes=0,
            ),
        )
        group.versions.append(
            CleanupVersion(
                asset_type=item.asset_type,
                asset_id=item.id,
                version=item.version,
                scene_number=item.scene_number,
                line_number=item.line_number,
                image_kind=item.image_kind,
                character_name=item.character_name,
                view=item.view,
                compilation_title=item.compilation_title,
                bytes=size,
                created_at=item.created_at,
            )
        )
        group.bytes += size
    ordered = sorted(groups.values(), key=lambda group: group.bytes, reverse=True)
    return CleanupList(groups=ordered, total_bytes=sum(group.bytes for group in ordered))


async def _lock_owners(session: AsyncSession, owner_id: uuid.UUID) -> None:
    """The user's series, then their projects, in id order (the lock order everywhere:
    a series before its episodes), so nothing changes while protection is decided."""
    await session.execute(
        select(Series.id).where(Series.owner_id == owner_id).order_by(Series.id).with_for_update()
    )
    await session.execute(
        select(Project.id)
        .where(Project.owner_id == owner_id)
        .order_by(Project.id)
        .with_for_update()
    )


async def delete_versions(
    session: AsyncSession, owner_id: uuid.UUID, refs: list[CleanupRef], *, storage: LocalStorage
) -> CleanupResult:
    """Delete the chosen old versions that are still unprotected (decided again under the
    locks); commits, then removes their files."""
    await _lock_owners(session, owner_id)
    allowed = {(item.asset_type, item.id): item for item in await _candidates(session, owner_id)}
    keys = {(ref.asset_type, ref.asset_id) for ref in refs}
    chosen = [allowed[key] for key in keys if key in allowed]
    seen: set[tuple[int, int]] = set()
    freed = 0
    for item in chosen:
        freed += await freed_bytes(storage, item.paths, seen)
    by_type: dict[CleanupAssetType, list[uuid.UUID]] = defaultdict(list)
    for item in chosen:
        by_type[item.asset_type].append(item.id)
    for asset_type, ids in by_type.items():
        model = _MODELS[asset_type]
        await session.execute(delete(model).where(model.id.in_(ids), model.is_current.is_(False)))
    if chosen:
        await storage_usage.mark_stale(session, owner_id)
    await session.commit()
    for item in chosen:
        for index, path in enumerate(item.paths):
            if not path:
                continue
            if item.asset_type == "clips" and index == _CLIP_FOLDER_INDEX:
                await storage.remove_dir(path)
            else:
                await storage.remove_file(path)
    return CleanupResult(
        deleted_count=len(chosen), skipped_count=len(keys) - len(chosen), freed_bytes=freed
    )
