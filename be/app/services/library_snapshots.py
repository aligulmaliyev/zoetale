"""Which library views a copied character used (M29, pure): read by the API schemas."""

from collections.abc import Sequence

from app.db.enums import REFERENCE_VIEW_ORDER, ContentStatus
from app.db.models.asset import CharacterDesignAsset
from app.db.models.character import Character


def library_views(character: Character) -> list[CharacterDesignAsset]:
    """The approved current views of a character with a file, `main` first."""
    views = []
    for view in REFERENCE_VIEW_ORDER:
        asset = character.current_design(view)
        if asset is not None and asset.status is ContentStatus.approved and asset.file_path:
            views.append(asset)
    return views


def snapshot_of(views: Sequence[CharacterDesignAsset]) -> list[dict[str, str]]:
    return [{"view": asset.view.value, "id": str(asset.id)} for asset in views]


def is_library_changed(character: Character, library_character: Character | None) -> bool:
    """Whether the library character's approved views differ from the ones the copy used
    (False when it has none approved: nothing to update to)."""
    if library_character is None or character.library_snapshot is None:
        return False
    current = snapshot_of(library_views(library_character))
    return bool(current) and current != character.library_snapshot
