"""Migration 0033 (M27, remove Veo) on a real database: the engine and tier columns go, old
Veo clips with their operations and costs stay untouched, and only series that never made
a clip switch to closed mouths. The downgrade brings the columns back filled."""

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
from tests.factories import TEST_OWNER_ID, make_completed_episode, make_completed_project

VEO_MODEL = "veo-3.1-fast-generate-preview"


@dataclass(frozen=True)
class Arranged:
    series_talking_without_clips: uuid.UUID
    series_talking_with_veo_clips: uuid.UUID
    series_closed: uuid.UUID
    narration: uuid.UUID
    veo_clip: uuid.UUID
    veo_operation: uuid.UUID
    veo_cost: uuid.UUID

    @property
    def series_ids(self) -> list[uuid.UUID]:
        return [
            self.series_talking_without_clips,
            self.series_talking_with_veo_clips,
            self.series_closed,
        ]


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
    """Rows built with the ORM at head; `_make_veo_era` turns them into 0032 rows."""
    without_clips, without_clips_episode, _, _ = make_completed_episode()
    with_clips, with_clips_episode, _, _ = make_completed_episode()
    closed, closed_episode, _, _ = make_completed_episode()
    narration = make_completed_project()
    veo_clip = with_clips_episode.scenes[0].current_clip
    assert veo_clip is not None
    session = AsyncSession(bind=connection)
    session.add_all(
        [
            without_clips,
            without_clips_episode,
            with_clips,
            with_clips_episode,
            closed,
            closed_episode,
            narration,
        ]
    )
    await session.flush()
    return Arranged(
        series_talking_without_clips=without_clips.id,
        series_talking_with_veo_clips=with_clips.id,
        series_closed=closed.id,
        narration=narration.id,
        veo_clip=veo_clip.id,
        veo_operation=uuid.uuid4(),
        veo_cost=uuid.uuid4(),
    )


async def _make_veo_era(connection: AsyncConnection, *, arranged: Arranged) -> None:
    """At revision 0032: two series still `talking` (one never made a clip), one `closed`;
    one series' clips were made by Veo Fast, with an operation and a cost row."""
    await connection.execute(
        text(
            "UPDATE series SET mouth_motion = 'talking', video_engine = 'veo' WHERE id = ANY(:ids)"
        ),
        {"ids": [arranged.series_talking_without_clips, arranged.series_talking_with_veo_clips]},
    )
    await connection.execute(
        text("UPDATE series SET mouth_motion = 'closed', video_engine = 'veo' WHERE id = :id"),
        {"id": arranged.series_closed},
    )
    await connection.execute(
        text(
            "DELETE FROM video_clip_assets WHERE scene_id IN (SELECT scenes.id FROM scenes "
            "JOIN projects ON projects.id = scenes.project_id WHERE projects.series_id = ANY(:ids))"
        ),
        {"ids": [arranged.series_talking_without_clips, arranged.series_closed]},
    )
    await connection.execute(
        text(
            "UPDATE video_clip_assets SET provider = 'gemini', model = :model, tier = 'fast' "
            "WHERE scene_id IN (SELECT scenes.id FROM scenes JOIN projects "
            "ON projects.id = scenes.project_id WHERE projects.series_id = :series)"
        ),
        {"model": VEO_MODEL, "series": arranged.series_talking_with_veo_clips},
    )
    await connection.execute(
        text(
            "INSERT INTO video_operations (id, clip_asset_id, segment_index, job_id, status, "
            "operation_name, duration_seconds, file_path) VALUES (:id, :clip, 0, :job, "
            "'succeeded', :name, 4, 'clips/segment-0.mp4')"
        ),
        {
            "id": arranged.veo_operation,
            "clip": arranged.veo_clip,
            "job": uuid.uuid4(),
            "name": f"models/veo/operations/{uuid.uuid4()}",
        },
    )
    await connection.execute(
        text(
            "INSERT INTO generation_costs (id, owner_id, series_id, kind, provider, model, "
            "units, cost_usd) VALUES (:id, :owner, :series, 'video', 'gemini', :model, "
            "'{\"seconds\": 4}', 0.4)"
        ),
        {
            "id": arranged.veo_cost,
            "owner": TEST_OWNER_ID,
            "series": arranged.series_talking_with_veo_clips,
            "model": VEO_MODEL,
        },
    )
    await connection.execute(
        text(
            "UPDATE projects SET video_engine = 'veo', video_model_tier = 'standard' WHERE id = :id"
        ),
        {"id": arranged.narration},
    )


async def _columns(connection: AsyncConnection) -> set[tuple[str, str]]:
    rows = await connection.execute(
        text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_name IN ('series', 'projects', 'video_clip_assets', 'scenes')"
        )
    )
    return {(row.table_name, row.column_name) for row in rows}


async def _read_upgraded(connection: AsyncConnection, *, arranged: Arranged) -> dict[str, Any]:
    mouths = await connection.execute(
        text("SELECT id, mouth_motion FROM series WHERE id = ANY(:ids)"),
        {"ids": arranged.series_ids},
    )
    clip = (
        await connection.execute(
            text("SELECT provider, model, status FROM video_clip_assets WHERE id = :id"),
            {"id": arranged.veo_clip},
        )
    ).one()
    operation = (
        await connection.execute(
            text("SELECT status, operation_name FROM video_operations WHERE id = :id"),
            {"id": arranged.veo_operation},
        )
    ).one()
    cost = (
        await connection.execute(
            text("SELECT provider, model, cost_usd FROM generation_costs WHERE id = :id"),
            {"id": arranged.veo_cost},
        )
    ).one()
    narration = (
        await connection.execute(
            text("SELECT format, stage, mouth_motion FROM projects WHERE id = :id"),
            {"id": arranged.narration},
        )
    ).one()
    prompts = await connection.scalars(
        text(
            "SELECT DISTINCT ambience_prompt FROM scenes WHERE project_id = :id "
            "OR project_id IN (SELECT id FROM projects WHERE series_id = ANY(:ids))"
        ),
        {"id": arranged.narration, "ids": arranged.series_ids},
    )
    return {
        "mouths": {row.id: row.mouth_motion for row in mouths},
        "clip": tuple(clip),
        "operation": tuple(operation),
        "cost": tuple(cost),
        "narration": tuple(narration),
        "ambience_prompts": list(prompts),
        "columns": await _columns(connection),
    }


async def _read_downgraded(connection: AsyncConnection, *, arranged: Arranged) -> dict[str, Any]:
    engines = await connection.execute(
        text("SELECT video_engine, video_model_tier FROM series WHERE id = ANY(:ids)"),
        {"ids": arranged.series_ids},
    )
    narration = (
        await connection.execute(
            text("SELECT video_engine, video_model_tier FROM projects WHERE id = :id"),
            {"id": arranged.narration},
        )
    ).one()
    tier = await connection.scalar(
        text("SELECT tier FROM video_clip_assets WHERE id = :id"), {"id": arranged.veo_clip}
    )
    return {
        "series": {tuple(row) for row in engines},
        "narration": tuple(narration),
        "clip_tier": tier,
    }


async def _cleanup(connection: AsyncConnection, *, arranged: Arranged) -> None:
    # Episodes first: their casts refer to the characters (RESTRICT). Costs, clips, and
    # operations go with their series and scenes (CASCADE).
    await connection.execute(
        text("DELETE FROM projects WHERE series_id = ANY(:ids)"), {"ids": arranged.series_ids}
    )
    await connection.execute(
        text("DELETE FROM series WHERE id = ANY(:ids)"), {"ids": arranged.series_ids}
    )
    await connection.execute(
        text("DELETE FROM projects WHERE id = :id"), {"id": arranged.narration}
    )


@pytest.fixture(scope="module")
def migrated(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[Arranged, dict[str, Any], dict[str, Any]]]:
    """Rows built at head, made Veo-era at 0032, upgraded to head (read), downgraded to
    0032 (read), and upgraded again; the rows are removed afterwards."""
    arranged: Arranged | None = None
    try:
        arranged = asyncio.run(_run(_build))
        command.downgrade(alembic_config, "0032")
        asyncio.run(_run(partial(_make_veo_era, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        upgraded = asyncio.run(_run(partial(_read_upgraded, arranged=arranged)))
        command.downgrade(alembic_config, "0032")
        downgraded = asyncio.run(_run(partial(_read_downgraded, arranged=arranged)))
        command.upgrade(alembic_config, "head")
        yield arranged, upgraded, downgraded
    finally:
        command.upgrade(alembic_config, "head")
        if arranged is not None:
            asyncio.run(_run(partial(_cleanup, arranged=arranged)))


def test_the_engine_and_tier_columns_are_gone_and_scenes_get_an_ambience_prompt(
    migrated: tuple[Arranged, dict[str, Any], dict[str, Any]],
) -> None:
    _, upgraded, _ = migrated
    columns = upgraded["columns"]

    for table in ("series", "projects"):
        assert (table, "video_engine") not in columns
        assert (table, "video_model_tier") not in columns
        assert (table, "video_resolution") in columns
    assert ("video_clip_assets", "tier") not in columns
    assert ("video_clip_assets", "model") in columns
    assert upgraded["ambience_prompts"] == [""]


def test_only_series_that_never_made_a_clip_close_their_mouths(
    migrated: tuple[Arranged, dict[str, Any], dict[str, Any]],
) -> None:
    arranged, upgraded, _ = migrated

    assert upgraded["mouths"] == {
        arranged.series_talking_without_clips: "closed",
        arranged.series_talking_with_veo_clips: "talking",
        arranged.series_closed: "closed",
    }


def test_old_veo_clips_their_operations_and_costs_are_kept(
    migrated: tuple[Arranged, dict[str, Any], dict[str, Any]],
) -> None:
    _, upgraded, _ = migrated

    assert upgraded["clip"] == ("gemini", VEO_MODEL, "approved")
    status, operation_name = upgraded["operation"]
    assert status == "succeeded" and operation_name.startswith("models/veo/operations/")
    provider, model, cost = upgraded["cost"]
    assert (provider, model, float(cost)) == ("gemini", VEO_MODEL, 0.4)
    assert upgraded["narration"] == ("narration", "completed", "closed")


def test_the_downgrade_restores_the_columns_filled(
    migrated: tuple[Arranged, dict[str, Any], dict[str, Any]],
) -> None:
    _, _, downgraded = migrated

    assert downgraded["series"] == {("runpod_wan", "lite")}
    assert downgraded["narration"] == ("runpod_wan", "lite")
    # A Veo clip's tier comes back from its model name.
    assert downgraded["clip_tier"] == "fast"
