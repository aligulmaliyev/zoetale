"""Compilation renders in the state machine: nothing depends on them, and they go to
draft (never while generating) when the compilation or an included episode changes."""

import uuid

import pytest

from app.db.enums import ContentStatus
from app.db.models.asset import CompilationRenderAsset
from app.db.models.compilation import Compilation
from app.errors import InvalidTransitionError
from app.services.state_machine import (
    InvalidationReason,
    check_compilation_can_change,
    invalidate_compilation_render,
    set_asset_status,
)


def _compilation(status: ContentStatus | None) -> Compilation:
    compilation = Compilation(
        id=uuid.uuid4(), series_id=uuid.uuid4(), title="Best of", episode_links=[]
    )
    compilation.current_render = (
        CompilationRenderAsset(
            id=uuid.uuid4(), version=1, is_current=True, status=status, render_snapshot=[]
        )
        if status is not None
        else None
    )
    return compilation


@pytest.mark.parametrize("status", [ContentStatus.approved, ContentStatus.pending_approval])
def test_a_reviewed_render_goes_to_draft_with_the_reason(status: ContentStatus) -> None:
    compilation = _compilation(status)
    render = compilation.current_render
    assert render is not None

    invalidations = invalidate_compilation_render(compilation, InvalidationReason.episode_changed)

    assert render.status is ContentStatus.draft
    assert [(item.item_type, item.item_id, item.reason) for item in invalidations] == [
        ("compilation_render", str(render.id), InvalidationReason.episode_changed)
    ]


@pytest.mark.parametrize("status", [None, ContentStatus.draft, ContentStatus.failed])
def test_nothing_to_invalidate(status: ContentStatus | None) -> None:
    compilation = _compilation(status)

    assert invalidate_compilation_render(compilation, InvalidationReason.compilation_edited) == []


def test_a_generating_render_blocks_changes() -> None:
    compilation = _compilation(ContentStatus.generating)

    with pytest.raises(InvalidTransitionError):
        check_compilation_can_change(compilation)
    with pytest.raises(InvalidTransitionError):
        invalidate_compilation_render(compilation, InvalidationReason.episode_changed)
    assert compilation.current_render is not None
    assert compilation.current_render.status is ContentStatus.generating


def test_approving_cascades_nowhere() -> None:
    compilation = _compilation(ContentStatus.pending_approval)
    render = compilation.current_render
    assert render is not None

    assert set_asset_status(compilation, render, ContentStatus.approved) == []
    with pytest.raises(InvalidTransitionError):
        set_asset_status(compilation, render, ContentStatus.pending_approval)
