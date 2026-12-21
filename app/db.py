import asyncio
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from common.config import settings


async def checkpoint_pool(stack):
    # LangGraph setup needs autocommit. Account transactions must keep their defaults.
    pool = AsyncConnectionPool(
        settings.DATABASE_URL,
        open=False,
        min_size=1,
        max_size=2 if settings.LOW_MEMORY_MODE else 4,
        timeout=15,
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
    )
    return await stack.enter_async_context(pool)


async def open_database(stack):
    pool = AsyncConnectionPool(
        settings.DATABASE_URL,
        open=False,
        min_size=1,
        max_size=3 if settings.LOW_MEMORY_MODE else 8,
        timeout=15 if settings.hosted else 8,
        check=AsyncConnectionPool.check_connection if settings.hosted else None,
        kwargs={
            "row_factory": dict_row,
            **({"prepare_threshold": None} if settings.hosted else {}),
        },
    )
    await stack.enter_async_context(pool)
    async with pool.connection() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(77208517)")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS ta_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        migrations = Path(__file__).with_name("migrations")
        for file in await asyncio.to_thread(sorted, migrations.glob("*.sql")):
            saved = await conn.execute(
                "SELECT 1 FROM ta_migrations WHERE version=%s", (file.name,)
            )
            if not await saved.fetchone():
                await conn.execute(await asyncio.to_thread(file.read_text))
                await conn.execute(
                    "INSERT INTO ta_migrations(version) VALUES (%s)", (file.name,)
                )
    return pool


async def query(app, sql, params=(), many=False):
    async with app.state.pool.connection() as conn:
        cur = await conn.execute(sql, params)
        if cur.description:
            return await cur.fetchall() if many else await cur.fetchone()
