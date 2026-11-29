"""Migrations 0047-0049 (M36: clips started early and RunPod's queue state, the cost
ledger's job index, pronunciation lists) on a real database: the downgrade to 0046 drops
only what they added and keeps every row; the upgrade brings the columns back at their
defaults."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from tests.factories import make_project, make_series

M36_COLUMNS = (
    ("series", "auto_start_clips"),
    ("series", "pronunciations"),
    ("projects", "auto_start_clips"),
    ("projects", "auto_clips_remaining_usd"),
    ("projects", "pronunciations"),
    ("video_operations", "provider_status"),
    ("video_operations", "execution_ms"),
)


@dataclass(frozen=True)
class Arranged:
    series: uuid.UUID
    project: uuid.UUID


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
    series = make_series()
    series.auto_start_clips = True
    series.pronunciations = [{"word": "Bakı", "say": "Baa-kuh"}]
    project = make_project()
    project.auto_start_clips = True
    project.auto_clips_remaining_usd = Decimal("1.5000")
    project.pronunciations = [{"word": "GIF", "say": "jif"}]
    session = AsyncSession(bind=connection)
    session.add_all([series, project])
    await session.flush()
    return Arranged(series=series.id, project=project.id)


async def _read(connection: AsyncConnection, *, arranged: Arranged) -> dict[str, Any]:
    columns = {
        (row.table_name, row.column_name)
        for row in await connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public'"
            )
        )
    }
    present = [column for column in M36_COLUMNS if column in columns]
    has_index = await connection.scalar(
        text("SELECT to_regclass('public.ix_generation_costs_job_id')")
    )
    rows = await connection.scalar(
        text(
            "SELECT (SELECT count(*) FROM series WHERE id = :series) "
            "+ (SELECT count(*) FROM projects WHERE id = :project)"
        ),
        {"series": arranged.series, "project": arranged.project},
    )
    values: dict[str, Any] = {}
    if ("projects", "pronunciations") in columns:
        row = (
            await connection.execute(
                text(
                    "SELECT p.auto_start_clips, p.auto_clips_remaining_usd, p.pronunciations, "
                    "s.auto_start_clips AS series_auto, s.pronunciations AS series_words "
                    "FROM projects p, series s WHERE p.id = :project AND s.id = :series"
                ),
                {"series": arranged.series, "project": arranged.project},
            )
        ).one()
        values = dict(row._mapping)
    return {
        "columns": len(present),
        "has_index": has_index is not None,
        "rows": rows,
        "values": values,
    }


async def _cleanup(connection: AsyncConnection, *, arranged: Arranged) -> None:
    await connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": arranged.project})
    await connection.execute(text("DELETE FROM series WHERE id = :id"), {"id": arranged.series})


@pytest.fixture(scope="module")
def migrated(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """Rows built at head (read), downgraded to 0046 (read), upgraded again (read); the
    rows are removed afterwards."""
    arranged: Arranged | None = None
    try:
        arranged = asyncio.run(_run(_build))
        at_head = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.downgrade(alembic_config, "0046")
        downgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        upgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        yield at_head, downgraded, upgraded
    finally:
        command.upgrade(alembic_config, "head")
        if arranged is not None:
            asyncio.run(_run(partial(_cleanup, arranged=arranged)))


def test_the_values_exist_at_head(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    at_head, _, _ = migrated
    assert at_head == {
        "columns": len(M36_COLUMNS),
        "has_index": True,
        "rows": 2,
        "values": {
            "auto_start_clips": True,
            "auto_clips_remaining_usd": Decimal("1.5000"),
            "pronunciations": [{"word": "GIF", "say": "jif"}],
            "series_auto": True,
            "series_words": [{"word": "Bakı", "say": "Baa-kuh"}],
        },
    }


def test_the_downgrade_drops_only_the_additions(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    _, downgraded, _ = migrated
    assert downgraded == {"columns": 0, "has_index": False, "rows": 2, "values": {}}


def test_the_upgrade_brings_the_columns_back_at_their_defaults(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    _, _, upgraded = migrated
    assert upgraded == {
        "columns": len(M36_COLUMNS),
        "has_index": True,
        "rows": 2,
        "values": {
            "auto_start_clips": False,
            "auto_clips_remaining_usd": None,
            "pronunciations": [],
            "series_auto": False,
            "series_words": [],
        },
    }
