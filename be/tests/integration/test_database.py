import asyncio

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, func, inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.enums import ContentStatus
from app.db.models.asset import ImageAsset
from app.db.models.scene import Scene
from tests.factories import add_image, add_scene, make_completed_project, make_project

APP_TABLES = {"projects", "scenes", "image_assets", "audio_assets", "render_assets", "jobs"}


async def _table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return await connection.run_sync(_sync_table_names)


def _sync_table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


async def test_migration_downgrade_and_upgrade(engine: AsyncEngine, alembic_config: Config) -> None:
    await asyncio.to_thread(command.downgrade, alembic_config, "base")
    assert not APP_TABLES & await _table_names(engine)

    await asyncio.to_thread(command.upgrade, alembic_config, "head")
    assert await _table_names(engine) >= APP_TABLES

    # Models and migrations must not drift apart.
    await asyncio.to_thread(command.check, alembic_config)


async def test_only_one_current_image_per_scene(db_session: AsyncSession) -> None:
    project = make_project()
    scene = add_scene(project)
    add_image(scene, ContentStatus.approved, version=1, is_current=True)
    add_image(scene, ContentStatus.draft, version=2, is_current=True)
    db_session.add(project)

    with pytest.raises(IntegrityError, match="uq_image_assets_scene_id_kind_current"):
        await db_session.flush()


async def test_many_non_current_versions_are_allowed(db_session: AsyncSession) -> None:
    project = make_project()
    scene = add_scene(project)
    for version in (1, 2, 3):
        add_image(scene, ContentStatus.draft, version=version, is_current=version == 3)
    db_session.add(project)
    await db_session.flush()

    current_count = await db_session.scalar(
        select(func.count()).where(ImageAsset.scene_id == scene.id, ImageAsset.is_current)
    )
    total_count = await db_session.scalar(
        select(func.count()).where(ImageAsset.scene_id == scene.id)
    )
    assert (current_count, total_count) == (1, 3)


async def test_status_check_constraint_rejects_unknown_value(db_session: AsyncSession) -> None:
    project = make_project()
    scene = add_scene(project)
    db_session.add(project)
    await db_session.flush()

    with pytest.raises(DBAPIError, match="ck_scenes_script_status_valid"):
        await db_session.execute(
            text("UPDATE scenes SET script_status = 'bogus' WHERE id = :id"), {"id": scene.id}
        )


async def test_scene_positions_can_be_swapped_in_one_transaction(
    db_session: AsyncSession,
) -> None:
    project = make_project()
    first, second = add_scene(project), add_scene(project)
    db_session.add(project)
    await db_session.flush()

    first.position, second.position = 1, 0
    await db_session.flush()
    await db_session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


async def test_duplicate_scene_position_is_rejected(db_session: AsyncSession) -> None:
    project = make_project()
    add_scene(project)
    add_scene(project).position = 0
    db_session.add(project)
    await db_session.flush()

    with pytest.raises(IntegrityError, match="uq_scenes_project_id_position"):
        await db_session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


async def test_deleting_project_cascades(db_session: AsyncSession) -> None:
    project = make_completed_project()
    db_session.add(project)
    await db_session.flush()
    project_id = project.id

    await db_session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})

    remaining = await db_session.scalars(select(Scene).where(Scene.project_id == project_id))
    assert remaining.all() == []
    assert await db_session.scalar(text("SELECT count(*) FROM image_assets")) == 0
