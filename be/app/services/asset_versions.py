"""Version bookkeeping shared by every versioned asset (scene images, audio, and clips,
renders, character design views, line audio, compilation renders).

Regenerating never overwrites: a new version row becomes current and the old one stays.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.enums import CharacterView, ContentStatus, ImageKind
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
from app.errors import InvalidTransitionError
from app.services.state_machine import (
    Asset,
    Invalidation,
    StatusScope,
    set_asset_status,
    set_restored_asset_status,
)

_ERROR_MESSAGE_MAX_CHARS = 2000

# Images and audio belong to a scene, renders to the project, design views to a character
# (versioned per view), line audio to a dialogue line, compilation renders to their
# compilation.
type VersionOwner = Scene | Project | Character | DialogueLine | Compilation


def _owner_column(model: type[Asset]) -> InstrumentedAttribute[uuid.UUID]:
    if issubclass(model, RenderAsset):
        return RenderAsset.project_id
    if issubclass(model, CharacterDesignAsset):
        return CharacterDesignAsset.character_id
    if issubclass(model, LineAudioAsset):
        return LineAudioAsset.line_id
    if issubclass(model, CompilationRenderAsset):
        return CompilationRenderAsset.compilation_id
    return model.scene_id


def _current_of(owner: VersionOwner, asset: Asset) -> Asset | None:
    """The owner's current version of the same kind as `asset` (for a design: same view)."""
    if isinstance(owner, Project | Compilation):
        return owner.current_render
    if isinstance(owner, Character):
        view = asset.view if isinstance(asset, CharacterDesignAsset) else CharacterView.main
        return owner.current_design(view)
    if isinstance(owner, DialogueLine):
        return owner.current_audio
    if isinstance(asset, VideoClipAsset):
        return owner.current_clip
    if isinstance(asset, ImageAsset):
        return owner.current_end_frame if asset.kind is ImageKind.end_frame else owner.current_image
    return owner.current_audio


def _make_current(owner: VersionOwner, asset: Asset) -> None:
    """Link `asset` to its owner and keep the owner's view-only `current_*` in step."""
    asset.is_current = True
    if isinstance(asset, RenderAsset) and isinstance(owner, Project):
        asset.project_id = owner.id
        owner.current_render = asset
    elif isinstance(asset, ImageAsset) and isinstance(owner, Scene):
        asset.scene_id = owner.id
        if asset.kind is ImageKind.end_frame:
            owner.current_end_frame = asset
        else:
            owner.current_image = asset
    elif isinstance(asset, AudioAsset) and isinstance(owner, Scene):
        asset.scene_id = owner.id
        owner.current_audio = asset
    elif isinstance(asset, VideoClipAsset) and isinstance(owner, Scene):
        asset.scene_id = owner.id
        owner.current_clip = asset
    elif isinstance(asset, CharacterDesignAsset) and isinstance(owner, Character):
        asset.character_id = owner.id
        owner.current_designs = [
            other for other in owner.current_designs if other.view is not asset.view
        ] + [asset]
    elif isinstance(asset, LineAudioAsset) and isinstance(owner, DialogueLine):
        asset.line_id = owner.id
        owner.current_audio = asset
    elif isinstance(asset, CompilationRenderAsset) and isinstance(owner, Compilation):
        asset.compilation_id = owner.id
        owner.current_render = asset
    else:
        raise TypeError(f"{type(asset).__name__} does not belong to {type(owner).__name__}.")


async def list_versions[
    AssetT: (
        ImageAsset,
        AudioAsset,
        RenderAsset,
        CharacterDesignAsset,
        LineAudioAsset,
        VideoClipAsset,
        CompilationRenderAsset,
    )
](
    session: AsyncSession,
    model: type[AssetT],
    owner_id: uuid.UUID,
    *,
    view: CharacterView | None = None,
    image_kind: ImageKind = ImageKind.scene,
) -> list[AssetT]:
    """Every version of one owner's asset, newest first (a design: of one `view`; a scene
    image: of one `image_kind`, M33)."""
    statement = select(model).where(_owner_column(model) == owner_id)
    if view is not None:
        statement = statement.where(CharacterDesignAsset.view == view)
    if model is ImageAsset:
        statement = statement.where(ImageAsset.kind == image_kind)
    return list(await session.scalars(statement.order_by(model.version.desc())))


async def _next_version(session: AsyncSession, asset: Asset, owner_id: uuid.UUID) -> int:
    model = type(asset)
    statement = select(func.max(model.version)).where(_owner_column(model) == owner_id)
    if isinstance(asset, CharacterDesignAsset):
        statement = statement.where(CharacterDesignAsset.view == asset.view)
    latest = await session.scalar(statement)
    return (latest or 0) + 1


async def _retire_current(
    session: AsyncSession, scope: StatusScope, current: Asset | None
) -> list[Invalidation]:
    """Make the current version non-current, invalidating it (and what depends on it).

    Raises InvalidTransitionError while it is still generating.
    """
    if current is None:
        return []
    if current.status is ContentStatus.generating:
        raise InvalidTransitionError(
            "A version is already being generated; wait until it finishes.",
            details={"asset_id": str(current.id)},
        )
    invalidations: list[Invalidation] = []
    if current.status in (ContentStatus.approved, ContentStatus.pending_approval):
        invalidations = set_asset_status(scope, current, ContentStatus.draft)
    current.is_current = False
    # Flush first: the partial unique index allows only one current row at a time.
    await session.flush()
    return invalidations


async def start_new_version[
    AssetT: (
        ImageAsset,
        AudioAsset,
        RenderAsset,
        CharacterDesignAsset,
        LineAudioAsset,
        VideoClipAsset,
        CompilationRenderAsset,
    )
](session: AsyncSession, scope: StatusScope, owner: VersionOwner, new_asset: AssetT) -> AssetT:
    """Make `new_asset` the current version and move it to `generating`.

    The previous current version is invalidated (approved / pending_approval -> draft,
    which cascades to the render and project stage) and kept on disk. Raises
    InvalidTransitionError while the previous version is still generating.
    """
    await _retire_current(session, scope, _current_of(owner, new_asset))
    new_asset.version = await _next_version(session, new_asset, owner.id)
    _make_current(owner, new_asset)
    session.add(new_asset)
    await session.flush()
    set_asset_status(scope, new_asset, ContentStatus.generating)
    return new_asset


async def add_version(session: AsyncSession, asset: Asset, owner_id: uuid.UUID) -> Asset:
    """M33: a version that is not current (a second image candidate): the next number, its
    initial `draft` status; changes no other version."""
    asset.version = await _next_version(session, asset, owner_id)
    session.add(asset)
    await session.flush()
    return asset


async def restore_version(
    session: AsyncSession, scope: StatusScope, owner: VersionOwner, asset: Asset
) -> list[Invalidation]:
    """Make an older, finished version current again, back in review (`pending_approval`).

    The previous current version is invalidated like on regenerate. Raises
    InvalidTransitionError if `asset` is already current, has no file (it never finished),
    or the current version is still generating.
    """
    if asset.is_current:
        raise InvalidTransitionError(
            "This version is already the current one.", details={"asset_id": str(asset.id)}
        )
    if asset.file_path is None or asset.status is not ContentStatus.draft:
        raise InvalidTransitionError(
            "Only a version that finished generating can be restored.",
            details={"asset_id": str(asset.id), "status": asset.status.value},
        )
    invalidations = await _retire_current(session, scope, _current_of(owner, asset))
    _make_current(owner, asset)
    await session.flush()
    return invalidations + set_restored_asset_status(scope, asset)


def format_error_message(error: BaseException) -> str:
    """The text stored in `error_message` columns: the error's message, bounded in length."""
    message = str(error) or type(error).__name__
    return message[:_ERROR_MESSAGE_MAX_CHARS]


def mark_failed(scope: StatusScope, asset: Asset, error: BaseException) -> None:
    set_asset_status(scope, asset, ContentStatus.failed)
    asset.error_message = format_error_message(error)
