"""Migrations 0050-0052 (M37: a clip version's seed and NAG, the `trim_clip` job, speech
pace and photo likeness) on a real database: the downgrade to 0049 drops only what they
added (and the `trim_clip` jobs) and keeps every other row; the upgrade brings the columns
back at their defaults."""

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
from app.db.enums import CharacterLikeness, ContentStatus, JobType, SpeechPace
from app.db.models.job import Job
from tests.factories import add_character, add_clip, add_image, add_scene, make_project, make_series

M37_COLUMNS = (
    ("video_clip_assets", "generation"),
    ("projects", "speech_pace"),
    ("series", "speech_pace"),
    ("characters", "speech_pace"),
    ("characters", "likeness"),
)


@dataclass(frozen=True)
class Arranged:
    series: uuid.UUID
    project: uuid.UUID
    character: uuid.UUID
    clip: uuid.UUID
    job: uuid.UUID


async def _run[T](work: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    """One committed transaction on a fresh engine (Alembic runs its own event loop)."""
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            return await work(connection)
    finally:
        await engine.dispose()


async def _build(connection: AsyncConnection) -> Arranged:
    series = make_series()
    series.speech_pace = SpeechPace.slow
    character = add_character(series, "Kama", "Kore")
    character.speech_pace = SpeechPace.fast
    character.likeness = CharacterLikeness.photoreal
    project = make_project()
    project.speech_pace = SpeechPace.slow
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved)
    clip = add_clip(scene, ContentStatus.pending_approval)
    clip.generation = {"seed": 7, "nag": None}
    session = AsyncSession(bind=connection)
    session.add_all([series, project])
    await session.flush()
    job = Job(
        owner_id=project.owner_id,
        project_id=project.id,
        job_type=JobType.trim_clip,
        target_id=clip.id,
        payload={},
    )
    session.add(job)
    await session.flush()
    return Arranged(series.id, project.id, character.id, clip.id, job.id)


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
    ids = {
        "series": arranged.series,
        "project": arranged.project,
        "character": arranged.character,
        "clip": arranged.clip,
        "job": arranged.job,
    }
    rows = await connection.scalar(
        text(
            "SELECT (SELECT count(*) FROM series WHERE id = :series) "
            "+ (SELECT count(*) FROM projects WHERE id = :project) "
            "+ (SELECT count(*) FROM characters WHERE id = :character) "
            "+ (SELECT count(*) FROM video_clip_assets WHERE id = :clip)"
        ),
        ids,
    )
    jobs = await connection.scalar(text("SELECT count(*) FROM jobs WHERE id = :job"), ids)
    values: dict[str, Any] = {}
    if ("characters", "likeness") in columns:
        row = (
            await connection.execute(
                text(
                    "SELECT p.speech_pace AS project_pace, s.speech_pace AS series_pace, "
                    "c.speech_pace AS character_pace, c.likeness, v.generation "
                    "FROM projects p, series s, characters c, video_clip_assets v "
                    "WHERE p.id = :project AND s.id = :series AND c.id = :character "
                    "AND v.id = :clip"
                ),
                ids,
            )
        ).one()
        values = dict(row._mapping)
    present = sum(1 for column in M37_COLUMNS if column in columns)
    return {"columns": present, "rows": rows, "trim_jobs": jobs, "values": values}


async def _cleanup(connection: AsyncConnection, *, arranged: Arranged) -> None:
    await connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": arranged.job})
    await connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": arranged.project})
    await connection.execute(text("DELETE FROM series WHERE id = :id"), {"id": arranged.series})


@pytest.fixture(scope="module")
def migrated(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    arranged: Arranged | None = None
    try:
        arranged = asyncio.run(_run(_build))
        at_head = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.downgrade(alembic_config, "0049")
        downgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        upgraded = asyncio.run(_run(partial(_read, arranged=arranged)))
        yield at_head, downgraded, upgraded
    finally:
        command.upgrade(alembic_config, "head")
        if arranged is not None:
            asyncio.run(_run(partial(_cleanup, arranged=arranged)))


def test_m37_migrations_down_and_up(
    migrated: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    at_head, downgraded, upgraded = migrated
    assert at_head == {
        "columns": len(M37_COLUMNS),
        "rows": 4,
        "trim_jobs": 1,
        "values": {
            "project_pace": "slow",
            "series_pace": "slow",
            "character_pace": "fast",
            "likeness": "photoreal",
            "generation": {"seed": 7, "nag": None},
        },
    }
    assert downgraded == {"columns": 0, "rows": 4, "trim_jobs": 0, "values": {}}
    assert upgraded == {
        "columns": len(M37_COLUMNS),
        "rows": 4,
        "trim_jobs": 0,
        "values": {
            "project_pace": "normal",
            "series_pace": "normal",
            "character_pace": "normal",
            "likeness": None,
            "generation": None,
        },
    }
