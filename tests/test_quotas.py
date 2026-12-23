"""Exercise real PostgreSQL transactions, never real providers."""

import asyncio
import secrets
from contextlib import AsyncExitStack
from datetime import date, timedelta
from uuid import uuid4

import httpx
import psycopg
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from accounts_helper import register
from app import accounts, db, main, quotas
from app.mcp_client import build_client
from common import llm, providers, provider_quota
from common.config import settings
from common.quota import Limit, reserve
from test_graph_flow import GOA


@pytest.fixture
def isolated(monkeypatch):
    host = conninfo_to_dict(settings.DATABASE_URL).get("host", "")
    assert host in ("127.0.0.1", "localhost", "::1") or host.startswith("/")
    schema = "quota_" + uuid4().hex
    with psycopg.connect(settings.DATABASE_URL) as c:
        c.execute(
            psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema))
        )
    cfg = settings.model_copy(
        update={
            "DATABASE_URL": make_conninfo(
                settings.DATABASE_URL, options="-csearch_path=" + schema
            )
        }
    )
    monkeypatch.setattr(db, "settings", cfg)
    monkeypatch.setattr(main, "settings", cfg)
    return cfg


@pytest_asyncio.fixture
async def pool(isolated):
    async with AsyncExitStack() as stack:
        yield await db.open_database(stack)


async def one(pool, sql, params=()):
    async with pool.connection() as conn:
        return await (await conn.execute(sql, params)).fetchone()


@pytest.mark.asyncio
async def test_parallel_admission_release_and_expiry(pool, isolated):
    cfg = isolated.model_copy(update={"MAX_CONCURRENT_WORKFLOWS": 2})
    ids = [uuid4() for _ in range(10)]
    results = await asyncio.gather(
        *(quotas.admit(pool, cfg, i, uuid4()) for i in ids), return_exceptions=True
    )
    assert sum(isinstance(v, Limit) for v in results) == 8
    async with pool.connection() as c:
        await c.execute(
            "UPDATE ta_workflow_usage SET lease_until=now()-interval '1 second'"
        )
    with pytest.raises(RuntimeError):
        async with quotas.workflow(pool, cfg, uuid4(), uuid4()):
            raise RuntimeError
    assert not (
        await one(
            pool, "SELECT count(*) n FROM ta_workflow_usage WHERE lease_until>now()"
        )
    )["n"]


@pytest.mark.asyncio
async def test_user_race_and_utc_reset(pool, isolated):
    cfg = isolated.model_copy(
        update={"PLANS_PER_DAY": 2, "MAX_CONCURRENT_WORKFLOWS": 12}
    )
    uid = uuid4()

    async def submit():
        async with quotas.workflow(pool, cfg, uuid4(), uid):
            return 1

    results = await asyncio.gather(
        *(submit() for _ in range(8)), return_exceptions=True
    )
    assert results.count(1) == 2 and sum(isinstance(v, Limit) for v in results) == 6
    async with pool.connection() as c:
        await c.execute(
            "UPDATE ta_attempts SET expires_at=now()-interval '1 second' WHERE bucket=%s",
            (accounts.digest("daily-plan:" + str(uid)),),
        )
    assert await submit() == 1


@pytest.mark.asyncio
async def test_provider_race_and_reset(pool, isolated):
    cfg = isolated.model_copy(update={"SERPAPI_PER_DAY": 2, "SERPAPI_PER_MONTH": 3})

    async def spend():
        async with pool.connection() as conn:
            return await reserve(conn, cfg, "SERPAPI")

    results = await asyncio.gather(
        *(spend() for _ in range(12)), return_exceptions=True
    )
    assert sum(isinstance(v, date) for v in results) == 2
    today = next(v for v in results if isinstance(v, date))
    with pytest.raises(Limit, match="tomorrow"):
        await spend()
    async with pool.connection() as c:
        await c.execute(
            "UPDATE ta_provider_days SET day=%s",
            (today.replace(day=1) - timedelta(days=1),),
        )
        await c.execute(
            "INSERT INTO ta_provider_days VALUES ('SERPAPI',%s,3,0)", (today,)
        )
    with pytest.raises(Limit, match="month"):
        await spend()
    async with pool.connection() as c:
        await c.execute(
            "UPDATE ta_provider_days SET day=day-interval '2 months' WHERE day=%s",
            (today,),
        )
    assert await spend() == today


@pytest.mark.asyncio
async def test_mcp_cache_and_cross_process_limit(pool, isolated, monkeypatch):
    cfg = isolated.model_copy(update={"OPEN_METEO_PER_MINUTE": 1})
    calls = []

    async def get(self, url, params):
        calls.append(url)
        return httpx.Response(
            200, json={"data": True}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(providers, "meter", provider_quota.outbound)
    url = "https://api.open-meteo.com/v1/forecast"
    async with AsyncExitStack() as stack:
        for i in range(2):
            client = build_client()
            await provider_quota.attach(stack, client, pool, cfg)
            env = client.connections["tripmate"]["env"]
            assert "DATABASE_URL" not in env
            for key in ("THINKAWAY_METER_PORT", "THINKAWAY_METER_KEY"):
                monkeypatch.setenv(key, env[key])
            if not i:
                results = await asyncio.gather(
                    *(providers.fetch(url, latitude=12) for _ in range(8))
                )
                assert all(r["data"] for r in results)
            else:
                with pytest.raises(providers.ProviderLimit):
                    await providers.fetch(url, latitude=13)
    assert len(calls) == 1
    assert (await one(pool, "SELECT requests FROM ta_provider_days"))["requests"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["groq", "openai"])
async def test_model_http_accounting_and_retries(pool, isolated, monkeypatch, provider):
    cfg = isolated.model_copy(
        update={
            "LLM_PROVIDER": provider,
            provider.upper() + "_API_KEY": secrets.token_hex(),
            "MODEL_NAME": "test-model",
            provider.upper() + "_PER_DAY": 2,
        }
    )
    monkeypatch.setattr(llm, "cfg", cfg)
    calls = []

    async def send(self, request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "id": "test",
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    tid = uuid4()
    async with quotas.workflow(pool, cfg, tid, uuid4()):
        assert await llm.ask("test", "test") == "ok"
        with pytest.raises(Limit):
            await llm.ask("test", "test")
    assert len(calls) == 2
    assert await one(
        pool, "SELECT requests,reported_tokens FROM ta_provider_days"
    ) == dict(requests=2, reported_tokens=15)
    usage = await one(pool, "SELECT * FROM ta_workflow_usage")
    assert usage["reported_tokens"] == 15 and usage["charged_tokens"] > 15


@pytest.mark.asyncio
async def test_parallel_token_boundary_and_resume(pool, isolated):
    tid, user = uuid4(), uuid4()
    cfg = isolated.model_copy(update={"MAX_WORKFLOW_TOKENS": 100})

    async def attempt():
        async with pool.connection() as c:
            return await reserve(c, cfg, "GROQ", thread=tid, tokens=50)

    async with quotas.workflow(pool, cfg, tid, user):
        results = await asyncio.gather(
            *(attempt() for _ in range(6)), return_exceptions=True
        )
        assert sum(isinstance(v, Limit) for v in results) == 4
    async with quotas.workflow(pool, cfg, tid, user):
        with pytest.raises(Limit):
            await attempt()
    assert (await one(pool, "SELECT requests FROM ta_provider_days"))["requests"] == 2


def test_persist_restart_and_free_reads(isolated, monkeypatch):
    cfg = isolated.model_copy(update={"PLANS_PER_DAY": 1})
    monkeypatch.setattr(main, "settings", cfg)
    with TestClient(main.app) as c:
        register(c)
        draft = c.post("/api/plan", json={"query": GOA}).json()
        assert draft["status"] == "awaiting_approval"
        cookies = c.cookies
    with TestClient(main.app) as c:
        c.cookies.update(cookies)
        c.headers["X-ThinkAway"] = "1"
        assert (
            c.get("/api/state/" + draft["thread_id"]).json()["draft"] == draft["draft"]
        )
        assert c.get("/api/trips").status_code == 200
        blocked = c.post("/api/plan", json={"query": GOA})
        assert blocked.status_code == 429 and "midnight UTC" in blocked.json()["detail"]


def test_auth_limits(isolated, monkeypatch):
    monkeypatch.setattr(
        accounts,
        "settings",
        isolated.model_copy(
            update={"REGISTER_IP_PER_10_MIN": 1, "LOGIN_EMAIL_PER_10_MIN": 1}
        ),
    )
    with TestClient(main.app) as c:
        fields = register(c)
        assert (
            c.post(
                "/api/register", json={**fields, "email": "second@example.org"}
            ).status_code
            == 429
        )
        assert c.post("/api/login", json=fields).status_code == 200
        assert c.post("/api/login", json=fields).status_code == 429


@pytest.mark.asyncio
async def test_mcp_process_enforces_postgres(pool, isolated):
    from langchain_mcp_adapters.tools import load_mcp_tools

    cfg = isolated.model_copy(update={"SERPAPI_PER_DAY": 1})
    async with AsyncExitStack() as stack:
        client = build_client()
        await provider_quota.attach(stack, client, pool, cfg)
        config = client.connections["tripmate"]
        config["env"].update(USE_MOCK_DATA="false", SERPAPI_KEY=secrets.token_hex())
        config["args"] = [
            "-c",
            """import httpx
from mcp_server.server import mcp
async def offline(self,url,params):
    return httpx.Response(200,json={"best_flights":[]},request=httpx.Request("GET",url))
httpx.AsyncClient.get=offline
mcp.run(transport="stdio")
""",
        ]
        session = await stack.enter_async_context(client.session("tripmate"))
        flight = next(
            t for t in await load_mcp_tools(session) if t.name == "search_flights"
        )
        args = dict(
            origin="Delhi", destination="Mumbai", depart_date="2035-01-01", travelers=1
        )
        first = await flight.ainvoke(args)
        assert "SerpAPI" in str(first)
        # MCP assigns fresh envelope IDs, even when returning an identical quote.
        assert (await flight.ainvoke(args))[0]["text"] == first[0]["text"]
        denied = await flight.ainvoke({**args, "depart_date": "2035-01-02"})
        assert "provider_limit" in str(denied) and "internal" in str(denied)
        assert (await one(pool, "SELECT requests FROM ta_provider_days"))[
            "requests"
        ] == 1


def test_api_token_limit_before_inference(isolated, monkeypatch):
    cfg = isolated.model_copy(
        update={
            "LLM_PROVIDER": "groq",
            "GROQ_API_KEY": secrets.token_hex(),
            "MAX_WORKFLOW_TOKENS": 1,
        }
    )
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(llm, "cfg", cfg)
    calls = []

    async def offline(self, req):
        calls.append(1)
        raise AssertionError

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline)
    with TestClient(main.app) as c:
        register(c)
        res = c.post("/api/plan", json={"query": GOA})
        assert res.status_code == 429
        assert "token budget" in res.json()["detail"] and not calls


@pytest.mark.asyncio
async def test_timeout_retry_cooldown_and_outage(pool, isolated, monkeypatch):
    async def meter(name, cooldown=0):
        async with pool.connection() as c:
            await reserve(c, isolated, "OPEN_METEO", cooldown=cooldown)

    calls = []

    async def get(self, url, params):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("test")
        return httpx.Response(
            429, headers={"Retry-After": "120"}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(providers, "meter", meter)
    monkeypatch.setattr(providers, "_cooldown", {})
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    for city in ("a", "b"):
        with pytest.raises(providers.ProviderLimit):
            await providers.fetch("https://api.open-meteo.com/v1/forecast", city=city)
    assert len(calls) == 2
    assert (await one(pool, "SELECT requests FROM ta_provider_days"))["requests"] == 2

    async def down(name):
        raise ConnectionError("accounting unavailable")

    monkeypatch.setattr(providers, "meter", down)
    with pytest.raises(ConnectionError):
        await providers.fetch("https://api.open-meteo.com/v1/forecast", city="c")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_concurrent_reservation_and_settlement(pool, isolated):
    from common.quota import reconcile

    tid = uuid4()

    async def request():
        async with pool.connection() as conn:
            day = await reserve(conn, isolated, "GROQ", thread=tid, tokens=200)
        async with pool.connection() as conn:
            await reconcile(conn, tid, "GROQ", day, 200, 25)

    async with quotas.workflow(pool, isolated, tid, uuid4()):
        await asyncio.gather(*(request() for _ in range(24)))
    assert await one(
        pool, "SELECT requests,reported_tokens FROM ta_provider_days"
    ) == dict(requests=24, reported_tokens=600)
    assert await one(
        pool, "SELECT charged_tokens,reported_tokens FROM ta_workflow_usage"
    ) == dict(charged_tokens=600, reported_tokens=600)


@pytest.mark.asyncio
async def test_durable_remote_mcp_window_and_cooldown(pool, isolated, monkeypatch):
    cfg = isolated.model_copy(update={"SERPAPI_PER_MINUTE": 1})
    monkeypatch.setattr(provider_quota, "settings", cfg)
    monkeypatch.delenv("THINKAWAY_METER_PORT", raising=False)
    await provider_quota.outbound("serp")
    with pytest.raises(Limit, match="minute"):
        await provider_quota.outbound("serp")
    async with pool.connection() as c:
        await c.execute(
            "UPDATE ta_provider_windows SET recent=ARRAY[now()-interval '61 seconds']"
        )
    await provider_quota.outbound("serp")
    await provider_quota.outbound("serp", 60)
    with pytest.raises(Limit, match="rate limited"):
        await provider_quota.outbound("serp")
    assert (await one(pool, "SELECT requests FROM ta_provider_days"))["requests"] == 2


@pytest.mark.asyncio
async def test_missing_usage_and_quota_restart(isolated):
    thread = uuid4()
    cfg = isolated.model_copy(update={"MAX_WORKFLOW_TOKENS": 100, "GROQ_PER_DAY": 1})
    async with AsyncExitStack() as stack:
        pool = await db.open_database(stack)
        async with quotas.workflow(pool, cfg, thread, uuid4()):
            async with pool.connection() as c:
                await reserve(c, cfg, "GROQ", thread=thread, tokens=100)
    async with AsyncExitStack() as stack:
        pool = await db.open_database(stack)
        async with quotas.workflow(pool, cfg, thread, uuid4()):
            with pytest.raises(Limit, match="tomorrow"):
                async with pool.connection() as c:
                    await reserve(c, cfg, "GROQ", thread=thread, tokens=1)
            with pytest.raises(Limit, match="token budget"):
                async with pool.connection() as c:
                    await reserve(c, cfg, "OPENAI", thread=thread, tokens=1)
        assert await one(
            pool, "SELECT charged_tokens,reported_tokens FROM ta_workflow_usage"
        ) == dict(charged_tokens=100, reported_tokens=0)
        assert (await one(pool, "SELECT count(*) n FROM ta_provider_days"))["n"] == 1


@pytest.mark.asyncio
async def test_small_hosted_pools_reconnect_locally(isolated, monkeypatch):
    # Exercise the hosted pool configuration only against our local test schema.
    cfg = isolated.model_copy(update={"hosted": True, "LOW_MEMORY_MODE": True})
    monkeypatch.setattr(db, "settings", cfg)
    async with AsyncExitStack() as stack:
        accounts = await db.open_database(stack)
        checkpoints = await db.checkpoint_pool(stack)
        for pool, cap in ((accounts, 3), (checkpoints, 2)):
            assert pool.min_size == 1 and pool.max_size == cap
            async with pool.connection() as conn:
                assert conn.autocommit == (pool is checkpoints)
                await conn.close()
            async with pool.connection() as replacement:
                assert replacement is not conn
                result = await replacement.execute("SELECT 1 AS ok")
                assert (await result.fetchone())["ok"] == 1
