import asyncio
import logging
import secrets
import traceback
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command, Overwrite
from pydantic import BaseModel, Field, field_validator

from app.mcp_client import build_client
from app.nodes.guardrail import classify
from common.config import settings
from common.llm import ModelError, ModelRateLimit, contains_secret
from common.observability import flush, span
from common.schemas import BudgetResult, TripConstraints

from common.quota import Limit
from common.provider_quota import attach
from . import accounts, trips, quotas
from .db import checkpoint_pool, open_database, query
from .graph import build_graph
from .nodes.agents import agent_status, completion_issue, is_one_way


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        try:
            async with asyncio.timeout(90 if settings.hosted else 15):
                saver = (
                    AsyncPostgresSaver(await checkpoint_pool(stack))
                    if settings.hosted
                    else await stack.enter_async_context(
                        AsyncPostgresSaver.from_conn_string(settings.DATABASE_URL)
                    )
                )
                await saver.setup()
                app.state.pool = await open_database(stack)
                app.state.hash_slots = asyncio.Semaphore(
                    2 if settings.LOW_MEMORY_MODE else 3
                )
                app.state.dummy_hash = await asyncio.to_thread(
                    accounts.hasher.hash, secrets.token_urlsafe()
                )
        except Exception:
            raise RuntimeError("PostgreSQL unavailable. Check DATABASE_URL.") from None
        app.state.graph = None
        app.state.saver = saver
        app.state.locks = [asyncio.Lock() for _ in range(128)]
        try:
            # A CPU-limited instance may need longer to import the stdio server.
            startup_timeout = settings.TOOL_TIMEOUT_SECONDS
            if settings.LOW_MEMORY_MODE:
                startup_timeout = max(60, startup_timeout)
            async with asyncio.timeout(startup_timeout):
                client = build_client()
                if settings.MCP_TRANSPORT == "stdio" and not settings.USE_MOCK_DATA:
                    await attach(stack, client, app.state.pool, settings)
                session = await stack.enter_async_context(client.session("tripmate"))
            tools = await asyncio.wait_for(
                load_mcp_tools(session), settings.TOOL_TIMEOUT_SECONDS
            )
        except Exception:
            logging.error("MCP unavailable")
        else:
            app.state.session = session
            app.state.graph = build_graph(tools, saver)
        yield
        await flush()


app = FastAPI(
    title="ThinkAway",
    description="Multi-Agent AI Travel Planning Platform",
    summary="Think smart. Get away.",
    lifespan=lifespan,
    # Interactive documentation uses external scripts. Keep it off production origins.
    docs_url=None if settings.COOKIE_SECURE else "/docs",
    redoc_url=None if settings.COOKIE_SECURE else "/redoc",
)

app.include_router(accounts.router)
app.include_router(trips.router)

dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
app.mount(
    "/assets", StaticFiles(directory=dist / "assets", check_dir=False), name="assets"
)

# Do not log thread URLs.
logging.getLogger("uvicorn.access").disabled = True
logger = logging.getLogger("uvicorn.error")


@app.middleware("http")
async def protect(request, call_next):
    if request.method in {"POST", "PATCH", "DELETE", "PUT"}:
        # A non-simple header requires a CORS preflight. No cross-origin grants.
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        if origin and origin not in {
            f"https://{host}",
            f"http://{host}" if not settings.COOKIE_SECURE else None,
        }:
            return JSONResponse({"detail": "Invalid request origin."}, 403)
        if request.headers.get("x-thinkaway") != "1" or request.headers.get(
            "sec-fetch-site", "same-origin"
        ) not in {"same-origin", "none"}:
            return JSONResponse({"detail": "Invalid request origin."}, 403)
    if request.method in {"POST", "PATCH", "PUT"}:
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 6 or int(length) > 32768:
            return JSONResponse({"detail": "Send a JSON request under 32 KiB."}, 413)
    try:
        response = await call_next(request)
    except Exception as exc:
        # Driver messages can contain bound values and service addresses.
        logger.error("Request failed (%s)", type(exc).__name__)
        response = JSONResponse(
            {"detail": "Service temporarily unavailable. Please retry."}, 503
        )
    if settings.COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    if request.url.path in ("/docs", "/redoc"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://fastapi.tiangolo.com; worker-src blob:"
        )
    return response


def safe_prompt(value):
    if contains_secret(value) or "\x00" in value:
        raise ValueError("Remove credentials or invalid characters.")
    return value


class Plan(BaseModel):
    _safe_query = field_validator("query")(safe_prompt)
    query: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    thread_id: UUID | None = None


class Resume(BaseModel):
    _safe_feedback = field_validator("feedback")(safe_prompt)
    thread_id: UUID
    action: Literal["approve", "revise"]
    feedback: str = Field(default="", max_length=2000)


class PlanResponse(BaseModel):
    thread_id: str
    status: Literal["blocked", "clarify", "awaiting_approval", "completed", "error"]
    message: str
    draft: str | None = None
    budget: BudgetResult | None = None
    constraints: TripConstraints | None = None
    routing: dict | None = None
    errors: list[str] = Field(default_factory=list)
    query: str = ""
    feedback: str = ""
    itinerary: str | None = None
    flights: dict | None = None
    hotels: dict | None = None
    weather: dict | None = None
    revision_count: int = 0
    revision_limit: int = settings.MAX_REVISIONS
    version: str | None = None
    steps: dict[str, str] = Field(default_factory=dict)
    one_way: bool = False
    demo: bool = settings.USE_MOCK_DATA


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    if any(
        str(e.get("msg", "")).endswith("Remove credentials or invalid characters.")
        for e in exc.errors()
    ):
        return JSONResponse(
            {"detail": "Remove credentials or invalid characters from your request."},
            422,
        )
    if request.url.path in {"/api/register", "/api/account/password"} and any(
        error["loc"][-1:] in (("password",), ("new_password",))
        for error in exc.errors()
    ):
        return JSONResponse(
            {
                "detail": "Use 6–12 characters, including at least one non-space character."
            },
            422,
        )
    return JSONResponse({"detail": "Check the request fields and length."}, 422)


@app.get("/", include_in_schema=False)
@app.get("/login", include_in_schema=False)
@app.get("/register", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
@app.get("/planner", include_in_schema=False)
@app.get("/settings", include_in_schema=False)
@app.get("/trips", include_in_schema=False)
@app.get("/trips/{trip_id}", include_in_schema=False)
async def home():
    if not await asyncio.to_thread((dist / "index.html").is_file):
        raise HTTPException(
            503, "Run npm --prefix frontend run build or open the Vite server."
        )
    return FileResponse(dist / "index.html")


@app.get("/health")
async def health():
    try:
        async with asyncio.timeout(3):
            if not app.state.graph:
                raise RuntimeError()
            await app.state.session.send_ping()
            await query(app, "SELECT 1 FROM ta_provider_days LIMIT 0")
            if settings.hosted:
                async with app.state.saver.conn.connection() as conn:
                    await conn.execute("SELECT 1")
            else:
                await app.state.saver.conn.execute("SELECT 1")
    except Exception:
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ok"}


def agent_steps(s):
    steps = {"guardrail": "Complete" if s["guardrail"]["allowed"] else "Blocked"}
    if not s["guardrail"]["allowed"]:
        return steps
    steps["supervisor"] = "Complete"
    for key in ("flight", "hotel", "weather", "budget", "itinerary"):
        if key not in s.get("selected_agents", []):
            steps[key] = "Skipped"
        elif (
            s.get("needs_clarification")
            and key in ("flight", "hotel", "weather")
            and agent_status(s, key) == "Complete"
        ):
            steps[key] = "Complete"
        elif s.get("needs_clarification"):
            steps[key] = "Clarification required"
        else:
            steps[key] = agent_status(s, key)
    if s.get("status") == "completed":
        steps["final"] = "Complete"
    elif s.get("status") == "clarify":
        steps["final"] = "Clarification required"
    return steps


def checked_state(values):
    if values.get("status") == "completed":
        issue = completion_issue(values, values.get("selected_agents", []))
        if issue:
            return {**values, "status": "clarify", "final_response": issue}
    return values


async def execute(uid, response, user, body=None, version=None):
    tid = str(uid)
    cfg = dict(
        configurable=dict(thread_id=tid),
        metadata=dict(app="thinkaway"),
        tags=["thinkaway"],
        run_name="trip_plan",
    )
    g = app.state.graph
    locks = app.state.locks
    lock = locks[uid.int % len(locks)]
    try:
        async with asyncio.timeout(120):
            new = isinstance(body, Plan) and body.thread_id is None
            if not new:
                await trips.owned(app, uid, user)
            before = await g.aget_state(cfg) if isinstance(body, Resume) else None
            async with lock, AsyncExitStack() as admission:
                if body is not None:
                    await admission.enter_async_context(
                        quotas.workflow(app.state.pool, settings, uid, user["id"])
                    )
                if new:
                    await query(
                        app,
                        "INSERT INTO ta_trips(thread_id,user_id,status) VALUES (%s,%s,'starting')",
                        (uid, user["id"]),
                    )
                else:
                    await trips.owned(app, uid, user)
                snap = await g.aget_state(cfg)
                value = None
                retry_node = False
                if isinstance(body, Plan):
                    if (
                        body.thread_id
                        and checked_state(snap.values).get("status") != "clarify"
                    ):
                        raise HTTPException(404, "No open clarification.")
                    value = dict(
                        user_query=body.query,
                        messages=[HumanMessage(body.query)],
                        revision_count=0,
                        errors=Overwrite([]) if body.thread_id else [],
                        trace=[],
                    )
                elif isinstance(body, Resume):
                    # A failed post-review node can be retried without consuming the decision twice.
                    retry_node = bool(
                        not snap.interrupts
                        and snap.next in (("itinerary",), ("final_response",))
                        and snap.values.get("itinerary")
                    )
                    if (
                        not before.interrupts
                        and not retry_node
                        and not (version and snap.values.get("status") == "completed")
                    ):
                        raise HTTPException(404, "No pending draft.")
                    if (
                        snap.interrupts
                        and before.interrupts
                        and before.interrupts[0].id == snap.interrupts[0].id
                        and (not version or version == snap.interrupts[0].id)
                    ):
                        if body.action == "revise":
                            with span("revision_guardrail", root=True):
                                if (
                                    not body.feedback.strip()
                                    or not (
                                        await classify(
                                            "Travel itinerary revision: "
                                            + body.feedback,
                                            revision=True,
                                        )
                                    ).allowed
                                ):
                                    raise HTTPException(
                                        422, "Describe a safe itinerary change."
                                    )
                        value = Command(resume=body.model_dump(exclude={"thread_id"}))
                if value is not None or retry_node:
                    action = (
                        body.action
                        if isinstance(body, Resume)
                        else ("plan" if new else "clarify")
                    )
                    with span("trip_" + action, root=True) as meta:
                        meta["retry"] = retry_node
                        result = await g.ainvoke(value, cfg)
                        meta["pending"] = bool(result and result.get("__interrupt__"))
                    snap = await g.aget_state(cfg)
                s = checked_state(snap.values)
                if not s:
                    raise HTTPException(404, "Trip not found.")
                pending = bool(snap.interrupts)
                response.headers["X-Revision"] = str(s.get("revision_count", 0))
                if pending:
                    response.headers["ETag"] = snap.interrupts[0].id
                status = "awaiting_approval" if pending else s["status"]
                if value is not None or retry_node:
                    await trips.save_summary(app, uid, user, s, status)
                agents = s.get("selected_agents")
                if value is not None:
                    for line in s.get("trace", [])[
                        len(before.values.get("trace", [])) if before else 0 :
                    ]:
                        logger.info("thinkaway %s", line)
                return PlanResponse(
                    thread_id=tid,
                    status=status,
                    query=s["user_query"],
                    demo=any(
                        (s.get(key) or {})
                        .get("notes", "")
                        .lower()
                        .startswith(("mock", "simulated"))
                        for key in ("flights", "hotels")
                    )
                    or (s.get("weather") or {})
                    .get("summary", "")
                    .lower()
                    .startswith(("mock", "simulated")),
                    feedback=s.get("feedback", ""),
                    itinerary=s.get("itinerary"),
                    flights=s.get("flights"),
                    hotels=s.get("hotels"),
                    weather=s.get("weather"),
                    revision_count=s.get("revision_count", 0),
                    steps=agent_steps(s),
                    one_way=is_one_way(s),
                    version=snap.interrupts[0].id if pending else None,
                    message="Review your draft" if pending else s["final_response"],
                    draft=s["itinerary"] if pending else None,
                    budget=s.get("budget"),
                    constraints=s.get("constraints"),
                    errors=s.get("errors", []),
                    routing=(
                        dict(selected_agents=agents, reason=s["routing_reason"])
                        if agents
                        else None
                    ),
                )
    except HTTPException:
        raise
    except (Limit, ModelRateLimit) as exc:
        raise HTTPException(429, str(exc)) from None
    except ModelError as exc:
        return PlanResponse(thread_id=tid, status="error", message=str(exc))
    except Exception as exc:
        logging.error(
            "Planning failure %s %s",
            type(exc).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
        )
        return PlanResponse(
            thread_id=tid,
            status="error",
            message="Planning is temporarily unavailable. Please retry.",
        )


@app.post("/api/plan")
async def plan(
    body: Plan, response: Response, user=Depends(accounts.require_user)
) -> PlanResponse:
    return await execute(body.thread_id or uuid4(), response, user, body)


@app.post("/api/resume")
async def resume(
    body: Resume,
    response: Response,
    if_match: str | None = Header(None),
    user=Depends(accounts.require_user),
) -> PlanResponse:
    return await execute(body.thread_id, response, user, body, if_match)


@app.get("/api/state/{thread_id}")
async def state(
    thread_id: UUID, response: Response, user=Depends(accounts.require_user)
) -> PlanResponse:
    return await execute(thread_id, response, user)
