"""Migration 0044 (M34, library characters in narration projects) on a real database: the
downgrade removes `project_characters` and the narration scenes' character links, keeps
every episode's, and the upgrade brings the table back."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.db.models.project_character import ProjectCharacter
from app.db.models.scene_character import SceneCharacter
from tests.factories import (
    add_character,
    add_scene,
    make_completed_episode,
    make_project,
    make_series,
)


@dataclass(frozen=True)
class Arranged:
    library: uuid.UUID
    series: uuid.UUID
    narration: uuid.UUID
    narration_scene: uuid.UUID
    episode_scene: uuid.UUID


async def _run[T](work: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    """Run `work` in one committed transaction on a fresh engine (Alembic runs its own
    event loop, so this test is synchronous)."""
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            return await work(connection)
    finally:
        await engine.dispose()


async def _build(connection: AsyncConnection) -> Arranged:
    library = make_series()
    library.is_library = True
    luna = add_character(library, "Luna")
    series, episode, _, _ = make_completed_episode()
    narration = make_project()
    narration.library_cast_links = [ProjectCharacter(character_id=luna.id, position=0)]
    scene = add_scene(narration)
    scene.lines = []
    scene.character_links = [SceneCharacter(character_id=luna.id, position=0)]
    session = AsyncSession(bind=connection)
    session.add_all([library, series, episode, narration])
    await session.flush()
    return Arranged(
        library=library.id,
        series=series.id,
        narration=narration.id,
        narration_scene=scene.id,
        episode_scene=episode.scenes[0].id,
    )


async def _read(connection: AsyncConnection, *, arranged: Arranged) -> dict[str, Any]:
    has_table = await connection.scalar(text("SELECT to_regclass('public.project_characters')"))
    casts = (
        await connection.scalar(
            text("SELECT count(*) FROM project_characters WHERE project_id = :id"),
            {"id": arranged.narration},
        )
        if has_table is not None
        else None
    )
    links = await connection.execute(
        text("SELECT scene_id, count(*) AS n FROM scene_characters GROUP BY scene_id")
    )
    by_scene = {row.scene_id: row.n for row in links}
    return {
        "has_table": has_table is not None,
        "casts": casts,
        "narration_links": by_scene.get(arranged.narration_scene, 0),
        "episode_links": by_scene.get(arranged.episode_scene, 0),
    }


async def _cleanup(connection: AsyncConnection, *, arranged: Arranged) -> None:
    # Projects first: casts and scene links refer to the characters (RESTRICT).
    await connection.execute(
        text("DELETE FROM projects WHERE id = :id OR series_id = :series"),
        {"id": arranged.narration, "series": arranged.series},
    )
    await connection.execute(
        text("DELETE FROM series WHERE id = ANY(:ids)"),
        {"ids": [arranged.library, arranged.series]},
    )


@pytest.fixture(scope="module")
def migrated(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """Rows built at head (read), downgraded to 0043 (read), upgraded again (read); the
    rows are removed afterwards."""
    arranged: Arranged | None = None
    try:
        arranged = asyncio.run(_run(_build))
        at_head = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.downgrade(alembic_config, "0043")
        downgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        upgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        yield at_head, downgraded, upgraded
    finally:
        command.upgrade(alembic_config, "head")
        if arranged is not None:
            asyncio.run(_run(partial(_cleanup, arranged=arranged)))


def test_the_rows_exist_at_head(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    at_head, _, _ = migrated
    assert at_head == {"has_table": True, "casts": 1, "narration_links": 1, "episode_links": 2}


def test_the_downgrade_removes_narration_casts_and_keeps_episode_links(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    _, downgraded, _ = migrated
    assert downgraded == {
        "has_table": False,
        "casts": None,
        "narration_links": 0,
        "episode_links": 2,
    }


def test_the_upgrade_brings_the_table_back_empty(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    _, _, upgraded = migrated
    assert upgraded == {"has_table": True, "casts": 0, "narration_links": 0, "episode_links": 2}
