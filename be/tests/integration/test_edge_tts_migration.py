"""Migration 0009 on a real database: edge rows move to Gemini voices, each replacement is
recorded, and only projects in progress get invalidations (completed ones are frozen)."""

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
from app.db.enums import ProjectStage
from tests.factories import make_completed_episode, make_completed_project

EDGE_NARRATOR = "en-US-AriaNeural"


@dataclass(frozen=True)
class Arranged:
    project_in_progress: uuid.UUID
    project_completed: uuid.UUID
    series_in_progress: uuid.UUID
    episode_in_progress: uuid.UUID
    series_completed: uuid.UUID
    episode_completed: uuid.UUID
    gemini_series: uuid.UUID
    character_ids: tuple[uuid.UUID, uuid.UUID]


async def _run[T](work: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    """Run `work` in one committed transaction on a fresh engine (this test is synchronous:
    Alembic runs its own event loop)."""
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            return await work(connection)
    finally:
        await engine.dispose()


async def _build(connection: AsyncConnection) -> Arranged:
    """Build the rows with the ORM at head (as Gemini); `_make_edge` turns them into edge
    rows once the database is back at revision 0008."""
    in_progress = make_completed_project()
    in_progress.stage = ProjectStage.render
    completed = make_completed_project()
    series, episode, ada, max_ = make_completed_episode()
    episode.stage = ProjectStage.render
    frozen_series, frozen_episode, _, _ = make_completed_episode()
    gemini_series, _, _, _ = make_completed_episode()
    session = AsyncSession(bind=connection)
    session.add_all([in_progress, completed, series, episode, frozen_series, frozen_episode])
    session.add(gemini_series)
    await session.flush()
    return Arranged(
        project_in_progress=in_progress.id,
        project_completed=completed.id,
        series_in_progress=series.id,
        episode_in_progress=episode.id,
        series_completed=frozen_series.id,
        episode_completed=frozen_episode.id,
        gemini_series=gemini_series.id,
        character_ids=(ada.id, max_.id),
    )


async def _make_edge(connection: AsyncConnection, *, arranged: Arranged) -> None:
    """At revision 0008 the database still allows `edge`."""
    in_progress, completed = arranged.project_in_progress, arranged.project_completed
    series, frozen_series = arranged.series_in_progress, arranged.series_completed
    await connection.execute(
        text(
            "UPDATE projects SET tts_provider = 'edge', voice_name = :voice "
            "WHERE id IN (:first, :second)"
        ),
        {"voice": EDGE_NARRATOR, "first": in_progress, "second": completed},
    )
    await connection.execute(
        text("UPDATE series SET tts_provider = 'edge', voice_name = :voice WHERE id IN (:a, :b)"),
        {"voice": EDGE_NARRATOR, "a": series, "b": frozen_series},
    )
    await connection.execute(
        text(
            "UPDATE characters SET voice_name = 'en-US-GuyNeural', "
            "voice_design_prompt = 'a deep voice' WHERE series_id IN (:a, :b)"
        ),
        {"a": series, "b": frozen_series},
    )


async def _rows(connection: AsyncConnection, sql: str, **parameters: Any) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in (await connection.execute(text(sql), parameters)).all()]


async def _statuses(connection: AsyncConnection, project_id: uuid.UUID) -> dict[str, set[str]]:
    scene_audio = await _rows(
        connection,
        "SELECT a.status FROM audio_assets a JOIN scenes s ON s.id = a.scene_id "
        "WHERE s.project_id = :id AND a.is_current",
        id=project_id,
    )
    line_audio = await _rows(
        connection,
        "SELECT a.status FROM line_audio_assets a JOIN dialogue_lines l ON l.id = a.line_id "
        "JOIN scenes s ON s.id = l.scene_id WHERE s.project_id = :id AND a.is_current",
        id=project_id,
    )
    images = await _rows(
        connection,
        "SELECT i.status FROM image_assets i JOIN scenes s ON s.id = i.scene_id "
        "WHERE s.project_id = :id AND i.is_current",
        id=project_id,
    )
    renders = await _rows(
        connection,
        "SELECT status FROM render_assets WHERE project_id = :id AND is_current",
        id=project_id,
    )
    stage = await _rows(connection, "SELECT stage FROM projects WHERE id = :id", id=project_id)
    return {
        "audio": {row[0] for row in scene_audio + line_audio},
        "images": {row[0] for row in images},
        "render": {row[0] for row in renders},
        "stage": {stage[0][0]},
    }


async def _cleanup(connection: AsyncConnection, *, arranged: Arranged) -> None:
    series_ids = [
        arranged.series_in_progress,
        arranged.series_completed,
        arranged.gemini_series,
    ]
    # Episodes first: their casts refer to the characters (RESTRICT).
    await connection.execute(
        text("DELETE FROM projects WHERE series_id = ANY(:ids)"), {"ids": series_ids}
    )
    await connection.execute(text("DELETE FROM series WHERE id = ANY(:ids)"), {"ids": series_ids})
    await connection.execute(
        text("DELETE FROM projects WHERE id = ANY(:ids)"),
        {"ids": [arranged.project_in_progress, arranged.project_completed]},
    )


@pytest.fixture(scope="module")
def migrated_from_edge(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[Arranged, dict[str, Any]]]:
    """Rows built at head, turned into edge rows at revision 0008, upgraded to head again;
    the rows are removed afterwards."""
    arranged: Arranged | None = None
    # The upgrade passes migration 0017 with rows present, which needs an admin email; given
    # here so the test never depends on a local .env.
    alembic_config.attributes["initial_admin_email"] = "owner@example.com"
    try:
        arranged = asyncio.run(_run(_build))
        command.downgrade(alembic_config, "0008")
        asyncio.run(_run(partial(_make_edge, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        yield arranged, asyncio.run(_run(partial(_read, arranged=arranged)))
    finally:
        command.upgrade(alembic_config, "head")
        alembic_config.attributes.pop("initial_admin_email", None)
        if arranged is not None:
            asyncio.run(_run(partial(_cleanup, arranged=arranged)))


async def _read(connection: AsyncConnection, *, arranged: Arranged) -> dict[str, Any]:
    voices = await _rows(
        connection,
        "SELECT id, tts_provider, voice_name FROM projects WHERE id = ANY(:ids)",
        ids=[arranged.project_in_progress, arranged.project_completed],
    )
    series = await _rows(
        connection,
        "SELECT id, tts_provider, voice_name FROM series WHERE id = ANY(:ids)",
        ids=[arranged.series_in_progress, arranged.series_completed, arranged.gemini_series],
    )
    characters = await _rows(
        connection,
        "SELECT series_id, name, voice_name, voice_design_prompt FROM characters "
        "WHERE series_id = ANY(:ids) ORDER BY series_id, position",
        ids=[arranged.series_in_progress, arranged.gemini_series],
    )
    replacements = await _rows(
        connection,
        "SELECT series_id, project_id, character_id, character_name, previous_voice, "
        "new_voice, reason FROM voice_replacements WHERE series_id = ANY(:series) "
        "OR project_id = ANY(:projects) ORDER BY created_at, character_name NULLS FIRST",
        series=[arranged.series_in_progress, arranged.series_completed, arranged.gemini_series],
        projects=[arranged.project_in_progress, arranged.project_completed],
    )
    return {
        "projects": {row[0]: row[1:] for row in voices},
        "series": {row[0]: row[1:] for row in series},
        "characters": characters,
        "replacements": replacements,
        "project_in_progress": await _statuses(connection, arranged.project_in_progress),
        "project_completed": await _statuses(connection, arranged.project_completed),
        "episode_in_progress": await _statuses(connection, arranged.episode_in_progress),
        "episode_completed": await _statuses(connection, arranged.episode_completed),
    }


def test_every_edge_voice_becomes_a_gemini_voice(
    migrated_from_edge: tuple[Arranged, dict[str, Any]],
) -> None:
    arranged, state = migrated_from_edge

    assert set(state["projects"].values()) == {("gemini", "Kore")}
    assert state["series"][arranged.series_in_progress] == ("gemini", "Kore")
    assert state["series"][arranged.series_completed] == ("gemini", "Kore")
    # The first prebuilt voices nobody in the series uses; a hand-picked voice's design
    # prompt is gone with it.
    assert [row[1:] for row in state["characters"] if row[0] == arranged.series_in_progress] == [
        ("Ada", "Achernar", None),
        ("Max", "Achird", None),
    ]


def test_a_series_already_on_gemini_is_untouched(
    migrated_from_edge: tuple[Arranged, dict[str, Any]],
) -> None:
    arranged, state = migrated_from_edge

    assert state["series"][arranged.gemini_series] == ("gemini", "Kore")
    assert [row[1:3] for row in state["characters"] if row[0] == arranged.gemini_series] == [
        ("Ada", "Kore"),
        ("Max", "Puck"),
    ]
    assert all(row[0] != arranged.gemini_series for row in state["replacements"])


def test_every_replacement_is_recorded(
    migrated_from_edge: tuple[Arranged, dict[str, Any]],
) -> None:
    arranged, state = migrated_from_edge
    ada_id, max_id = arranged.character_ids

    assert {row[6] for row in state["replacements"]} == {"edge_tts_removed"}
    assert sorted(
        (row[0] or row[1], row[3] or "", row[4], row[5]) for row in state["replacements"]
    ) == sorted(
        [
            (arranged.project_in_progress, "", EDGE_NARRATOR, "Kore"),
            (arranged.project_completed, "", EDGE_NARRATOR, "Kore"),
            (arranged.series_in_progress, "", EDGE_NARRATOR, "Kore"),
            (arranged.series_in_progress, "Ada", "en-US-GuyNeural", "Achernar"),
            (arranged.series_in_progress, "Max", "en-US-GuyNeural", "Achird"),
            (arranged.series_completed, "", EDGE_NARRATOR, "Kore"),
            (arranged.series_completed, "Ada", "en-US-GuyNeural", "Achernar"),
            (arranged.series_completed, "Max", "en-US-GuyNeural", "Achird"),
        ]
    )
    own = {row[3]: row[2] for row in state["replacements"] if row[0] == arranged.series_in_progress}
    assert own == {None: None, "Ada": ada_id, "Max": max_id}


def test_projects_in_progress_go_back_to_the_voiceover(
    migrated_from_edge: tuple[Arranged, dict[str, Any]],
) -> None:
    _, state = migrated_from_edge

    for key in ("project_in_progress", "episode_in_progress"):
        assert state[key] == {
            "audio": {"draft"},
            "images": {"approved"},
            "render": {"draft"},
            "stage": {"voiceover"},
        }, key


def test_completed_projects_and_episodes_are_frozen(
    migrated_from_edge: tuple[Arranged, dict[str, Any]],
) -> None:
    _, state = migrated_from_edge

    for key in ("project_completed", "episode_completed"):
        assert state[key] == {
            "audio": {"approved"},
            "images": {"approved"},
            "render": {"approved"},
            "stage": {"completed"},
        }, key
