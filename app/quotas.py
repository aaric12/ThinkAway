"""Database-backed admission for authenticated graph mutations."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx

from common.llm import workflow_client
from common.quota import Limit, reconcile, reserve
from .accounts import increment

# Longer than execute's hard deadline. A crashed worker cannot strand a slot.
LEASE_SECONDS = 135


async def charge_user(conn, cfg, user):
    live = not cfg.USE_MOCK_DATA or not cfg.keyless
    burst = (
        min(cfg.LIVE_PLANS_PER_10_MIN, cfg.PLANS_PER_10_MIN)
        if live
        else cfg.PLANS_PER_10_MIN
    )
    for prefix, cap, daily, message in (
        (
            "live-plan:" if live else "demo-plan:",
            burst,
            False,
            "Planning limit reached. Try again in ten minutes.",
        ),
        (
            "daily-plan:",
            cfg.PLANS_PER_DAY,
            True,
            "Daily planning limit reached. Try again after midnight UTC.",
        ),
    ):
        if await increment(conn, prefix + str(user), daily) > cap:
            raise Limit(message)


async def admit(pool, cfg, thread, user):
    lease = uuid4()
    async with pool.connection() as conn:
        # Serialize admission, never hold a transaction while running a graph.
        await conn.execute("SELECT pg_advisory_xact_lock(77208518)")
        busy = await (
            await conn.execute(
                """SELECT count(*) AS active, bool_or(thread_id=%s) AS duplicate
            FROM ta_workflow_usage WHERE lease_until>clock_timestamp()""",
                (thread,),
            )
        ).fetchone()
        if busy["duplicate"] or busy["active"] >= cfg.MAX_CONCURRENT_WORKFLOWS:
            raise Limit("Planning is busy. Please try again shortly.")
        await charge_user(conn, cfg, user)
        await conn.execute(
            """INSERT INTO ta_workflow_usage(thread_id,lease,lease_until)
            VALUES (%s,%s,clock_timestamp()+%s*interval '1 second')
            ON CONFLICT(thread_id) DO UPDATE SET lease=excluded.lease,lease_until=excluded.lease_until""",
            (thread, lease, LEASE_SECONDS),
        )
    return lease


def model_http(pool, cfg, thread):
    provider = cfg.LLM_PROVIDER.upper()
    if provider not in ("GROQ", "OPENAI"):
        raise Limit("This model provider has no configured usage policy.")

    async def before(request):
        # Count at the HTTP boundary, including tool schemas and structured prompts.
        # UTF-8 bytes conservatively bound visible input; allow for chat framing.
        payload = json.loads(request.content)
        output = payload.get("max_completion_tokens") or payload.get("max_tokens")
        if type(output) is not int or output <= 0:
            raise Limit("This model request has no output limit.")
        amount = len(request.content) + 1024 + output
        async with pool.connection() as conn:
            day = await reserve(conn, cfg, provider, thread=thread, tokens=amount)
        request.extensions["quota"] = (day, amount)

    async def after(response):
        if response.status_code == 429:
            retry = response.headers.get("retry-after", "")
            if retry.isdecimal() and len(retry) <= 8 and int(retry) > 0:
                async with pool.connection() as conn:
                    await reserve(conn, cfg, provider, cooldown=min(int(retry), 86400))
        if not response.is_success:
            return
        await response.aread()
        try:
            usage = response.json().get("usage") or {}
        except (ValueError, AttributeError):
            return
        day, amount = response.request.extensions["quota"]
        if isinstance(usage, dict) and usage.get("total_tokens"):
            try:
                async with pool.connection() as conn:
                    await reconcile(
                        conn, thread, provider, day, amount, usage["total_tokens"]
                    )
            except Exception:
                # Never replay a successful billable request on accounting failure.
                logging.warning("Usage settlement failed. Reservation retained.")

    return httpx.AsyncClient(
        timeout=cfg.TOOL_TIMEOUT_SECONDS,
        event_hooks={"request": [before], "response": [after]},
    )


@asynccontextmanager
async def workflow(pool, cfg, thread, user):
    lease = await admit(pool, cfg, thread, user)
    try:
        if cfg.keyless:
            yield
        else:
            async with await asyncio.to_thread(model_http, pool, cfg, thread) as client:
                token = workflow_client.set(client)
                try:
                    yield
                finally:
                    workflow_client.reset(token)
    finally:
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE ta_workflow_usage SET lease=NULL,lease_until=NULL WHERE thread_id=%s AND lease=%s",
                (thread, lease),
            )
