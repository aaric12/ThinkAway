"""Let a private stdio MCP process reserve requests without database credentials."""

import asyncio
import os
import secrets

import psycopg
from psycopg.rows import dict_row

from .config import settings
from .quota import Limit, ProviderCooldown, reserve

PROVIDERS = {"serp": "SERPAPI", "weather": "OPEN_METEO"}


async def attach(stack, client, pool, cfg):
    # Loopback only. One capability per MCP lifetime; no SQL or user data on the wire.
    secret = secrets.token_hex(32)

    async def handle(reader, writer):
        try:
            async with asyncio.timeout(6):
                key, name, seconds = (await reader.readline()).decode("ascii").split()
                if not secrets.compare_digest(key, secret):
                    return
                cooldown = int(seconds)
                if not 0 <= cooldown <= 86400:
                    return
                async with pool.connection() as conn:
                    await reserve(conn, cfg, PROVIDERS[name], cooldown=cooldown)
                writer.write(b"ok\n")
                await writer.drain()
        except ProviderCooldown:
            writer.write(b"cooldown\n")
        except Limit:
            writer.write(b"limited\n")
        except Exception:
            # Invalid or unavailable requests must not authorize spending.
            return
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, limit=128)
    await stack.enter_async_context(server)
    client.connections["tripmate"]["env"].update(
        THINKAWAY_METER_PORT=str(server.sockets[0].getsockname()[1]),
        THINKAWAY_METER_KEY=secret,
    )


async def outbound(name, cooldown=0):
    port = os.getenv("THINKAWAY_METER_PORT")
    if not port:
        # Independently launched private HTTP MCP uses its own database connection.
        async with await psycopg.AsyncConnection.connect(
            settings.DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=5,
            prepare_threshold=None,
        ) as conn:
            await reserve(conn, settings, PROVIDERS[name], cooldown=cooldown)
        return
    async with asyncio.timeout(7):
        reader, writer = await asyncio.open_connection("127.0.0.1", int(port))
        try:
            key = os.environ["THINKAWAY_METER_KEY"]
            writer.write(f"{key} {name} {cooldown}\n".encode("ascii"))
            await writer.drain()
            result = await reader.readline()
            if result == b"cooldown\n":
                raise ProviderCooldown("Provider is rate limited. Please try later.")
            if result == b"limited\n":
                raise Limit("Provider request limit reached.")
            if result != b"ok\n":
                raise RuntimeError("Request accounting unavailable")
        finally:
            writer.close()
