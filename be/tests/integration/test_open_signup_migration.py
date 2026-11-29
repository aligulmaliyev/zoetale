"""Migration 0060 (M47: open sign-up and credit gifts) on a real database: the upgrade opens
sign-up, gives the Free plan no one-time credits, and seeds the inactive launch gift; the
downgrade takes the gift credits back out of the balances they were added to and restores
the Free plan's 250. Afterwards the test baseline (`restore_pre_m47_baseline`) is put back
for the tests that follow."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterator
from functools import partial
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from tests.accounts import restore_pre_m47_baseline

_FREE_CREDITS = (
    "SELECT e.value FROM plan_entitlements e JOIN plans p ON p.id = e.plan_id "
    "WHERE p.code = 'free' AND e.key = 'one_time_credits'"
)


async def _run[T](work: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            return await work(connection)
    finally:
        await engine.dispose()


async def _arrange(connection: AsyncConnection) -> uuid.UUID:
    """A user who claimed a 250-credit gift and bought 50 more."""
    user_id = uuid.uuid4()
    await connection.execute(
        text(
            "INSERT INTO users (id, email, credits_lasting) VALUES (:id, 'gifted@example.com', 300)"
        ),
        {"id": user_id},
    )
    for kind, delta in (("gift", 250), ("purchase", 50)):
        await connection.execute(
            text(
                "INSERT INTO credit_entries (id, user_id, kind, bucket, delta, note) "
                "VALUES (gen_random_uuid(), :user, :kind, 'lasting', :delta, '')"
            ),
            {"user": user_id, "kind": kind, "delta": delta},
        )
    return user_id


async def _read(connection: AsyncConnection, *, user_id: uuid.UUID) -> dict[str, Any]:
    flag = await connection.scalar(
        text("SELECT is_enabled FROM feature_flags WHERE key = 'open_signups'")
    )
    has_gifts = await connection.scalar(text("SELECT to_regclass('credit_gifts') IS NOT NULL"))
    gifts = (
        [
            tuple(row)
            for row in await connection.execute(
                text("SELECT name->>'en', credits, kind, max_claims, is_active FROM credit_gifts")
            )
        ]
        if has_gifts
        else None
    )
    kinds = sorted(
        await connection.scalars(
            text("SELECT kind FROM credit_entries WHERE user_id = :id"), {"id": user_id}
        )
    )
    lasting = await connection.scalar(
        text("SELECT credits_lasting FROM users WHERE id = :id"), {"id": user_id}
    )
    return {
        "open_signups": flag,
        "free_credits": await connection.scalar(text(_FREE_CREDITS)),
        "gifts": gifts,
        "entries": kinds,
        "lasting": lasting,
    }


async def _cleanup(connection: AsyncConnection, *, user_id: uuid.UUID) -> None:
    await connection.execute(
        text("DELETE FROM credit_entries WHERE user_id = :id"), {"id": user_id}
    )
    await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})


@pytest.fixture(scope="module")
def migrated(
    alembic_config: Config, migrated_database: None
) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    database_url = get_settings().test_database_url
    user_id: uuid.UUID | None = None
    try:
        user_id = asyncio.run(_run(_arrange))
        command.downgrade(alembic_config, "0059")
        downgraded = asyncio.run(_run(partial(_read, user_id=user_id)))
        command.upgrade(alembic_config, "head")
        upgraded = asyncio.run(_run(partial(_read, user_id=user_id)))
        yield downgraded, upgraded
    finally:
        command.upgrade(alembic_config, "head")
        if user_id is not None:
            asyncio.run(_run(partial(_cleanup, user_id=user_id)))
        restore_pre_m47_baseline(database_url)


def test_0060_opens_sign_up_and_seeds_the_launch_gift(
    migrated: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    downgraded, upgraded = migrated
    assert downgraded == {
        "open_signups": None,
        "free_credits": 250,
        "gifts": None,
        "entries": ["purchase"],
        "lasting": 50,
    }
    assert upgraded == {
        "open_signups": True,
        "free_credits": 0,
        "gifts": [("Launch gift — first 50 creators", 250, "first_n", 50, False)],
        "entries": ["purchase"],
        "lasting": 50,
    }
