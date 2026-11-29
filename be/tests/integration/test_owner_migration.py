"""Migration 0017 on a real database: existing data needs INITIAL_ADMIN_EMAIL (the admin who
can claim it); without one the migration stops before changing anything, and no row is ever
left without an owner."""

import asyncio
import importlib.util
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.db.base import FIRST_ADMIN_ID
from tests.factories import make_series

_MIGRATION = (
    Path(__file__).resolve().parents[2] / "alembic" / "versions" / "2026_10_01_0017_owners.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("owners_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_data_without_an_initial_admin_email_is_refused() -> None:
    problem = _migration().missing_admin_problem(has_existing_rows=True, initial_admin_email=" ")

    assert problem is not None
    assert "INITIAL_ADMIN_EMAIL" in problem and "Nothing was changed" in problem


@pytest.mark.parametrize(
    ("has_existing_rows", "initial_admin_email"),
    [(False, ""), (True, "owner@example.com"), (False, "owner@example.com")],
)
def test_the_migration_may_run(has_existing_rows: bool, initial_admin_email: str) -> None:
    problem = _migration().missing_admin_problem(
        has_existing_rows=has_existing_rows, initial_admin_email=initial_admin_email
    )

    assert problem is None


async def _scalar(sql: str, **parameters: object) -> object:
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            return (await connection.execute(text(sql), parameters)).scalar()
    finally:
        await engine.dispose()


async def _execute(sql: str, **parameters: object) -> None:
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(sql), parameters)
    finally:
        await engine.dispose()


def _has_owner_column() -> object:
    return asyncio.run(
        _scalar(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_name = 'series' AND column_name = 'owner_id')"
        )
    )


@pytest.fixture
def at_0016(alembic_config: Config, migrated_database: None) -> Iterator[Config]:
    """The database at revision 0016; back at head (and emptied) afterwards."""
    try:
        command.downgrade(alembic_config, "0016")
        yield alembic_config
    finally:
        alembic_config.attributes["initial_admin_email"] = "owner@example.com"
        command.upgrade(alembic_config, "head")
        alembic_config.attributes.pop("initial_admin_email", None)
        asyncio.run(_execute("DELETE FROM series"))


def test_existing_data_stops_the_migration_without_an_admin_email(at_0016: Config) -> None:
    asyncio.run(_add_series_at_0016())
    at_0016.attributes["initial_admin_email"] = ""

    with pytest.raises(RuntimeError, match="INITIAL_ADMIN_EMAIL is empty"):
        command.upgrade(at_0016, "head")

    assert _has_owner_column() is False
    assert asyncio.run(_scalar("SELECT count(*) FROM series")) == 1


def test_existing_data_goes_to_the_first_admin_with_an_admin_email(at_0016: Config) -> None:
    series_id = asyncio.run(_add_series_at_0016())
    at_0016.attributes["initial_admin_email"] = "owner@example.com"

    command.upgrade(at_0016, "head")

    owner = asyncio.run(_scalar("SELECT owner_id FROM series WHERE id = :id", id=series_id))
    assert owner == FIRST_ADMIN_ID
    assert asyncio.run(_scalar("SELECT count(*) FROM series WHERE owner_id IS NULL")) == 0


def test_an_empty_database_needs_no_admin_email(at_0016: Config) -> None:
    at_0016.attributes["initial_admin_email"] = ""

    command.upgrade(at_0016, "head")

    assert _has_owner_column() is True


async def _add_series_at_0016() -> uuid.UUID:
    """A series row as it was before accounts (no `owner_id` column yet)."""
    series = make_series()
    columns = {
        column.name: getattr(series, column.key)
        for column in type(series).__table__.columns
        if column.name not in {"owner_id", "created_at", "updated_at"}
        and getattr(series, column.key) is not None
    }
    names = ", ".join(columns)
    values = ", ".join(f":{name}" for name in columns)
    await _execute(f"INSERT INTO series ({names}) VALUES ({values})", **columns)  # noqa: S608
    return series.id
