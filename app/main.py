import asyncio
import logging
import traceback
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langchain_core.messages import HumanMessage
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.mcp_client import build_client
from app.nodes.guardrail import classify
from common.config import settings
from common.schemas import BudgetResult, TripConstraints

from .graph import build_graph


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        try:
            async with asyncio.timeout(15):
                saver = await stack.enter_async_context(
                    AsyncPostgresSaver.from_conn_string(settings.DATABASE_URL)
                )
                await saver.setup()
        except Exception:
            raise RuntimeError("PostgreSQL unavailable. Check DATABASE_URL.") from None
        app.state.graph = None
        app.state.saver = saver
        app.state.locks = [asyncio.Lock() for _ in range(128)]
        try:
            async with asyncio.timeout(settings.TOOL_TIMEOUT_SECONDS):
                session = await stack.enter_async_context(
                    build_client().session("tripmate")
                )
            tools = await asyncio.wait_for(
                load_mcp_tools(session), settings.TOOL_TIMEOUT_SECONDS
            )
        except Exception:
            logging.error("MCP unavailable")
        else:
            app.state.session = session
            app.state.graph = build_graph(tools, saver)
        yield


app = FastAPI(
    title="ThinkAway",
    description="Multi-Agent AI Travel Planning Platform",
    summary="Think smart. Get away.",
    lifespan=lifespan,
)

templates = Jinja2Templates(directory="app/templates")
app.mount("/static", StaticFiles(directory="app/static"), name="static")

# State URLs contain bearer identifiers. Keep them out of Uvicorn access logs.
logging.getLogger("uvicorn.access").disabled = True
logger = logging.getLogger("uvicorn.error")


@app.middleware("http")
async def protect(request, call_next):
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 6 or int(length) > 32768:
            return JSONResponse({"detail": "Send a JSON request under 32 KiB."}, 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://cdnjs.cloudflare.com; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


class Plan(BaseModel):
    query: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    thread_id: UUID | None = None


class Resume(BaseModel):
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


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Check the request fields and length."}, 422)


@app.get("/")
async def home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"demo_prices": settings.USE_MOCK_DATA or not settings.SERPAPI_KEY},
    )


@app.get("/health")
async def health():
    try:
        async with asyncio.timeout(3):
            if not app.state.graph:
                raise RuntimeError()
            await app.state.session.send_ping()
            await app.state.saver.conn.execute("SELECT 1")
    except Exception:
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ok"}


async def execute(uid, response, body=None, version=None):
    tid = str(uid)
    cfg = dict(
        configurable=dict(thread_id=tid),
        metadata=dict(thread_id=tid, app="thinkaway"),
        tags=["thinkaway"],
        run_name="trip_plan",
    )
    g = app.state.graph
    locks = app.state.locks
    lock = locks[uid.int % len(locks)]
    try:
        async with asyncio.timeout(120):
            before = await g.aget_state(cfg) if isinstance(body, Resume) else None
            async with lock:
                snap = await g.aget_state(cfg)
                value = None
                retry_node = False
                if isinstance(body, Plan):
                    if body.thread_id and snap.values.get("status") != "clarify":
                        raise HTTPException(404, "No open clarification.")
                    value = dict(
                        user_query=body.query,
                        messages=[HumanMessage(body.query)],
                        revision_count=0,
                        errors=[],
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
                            if (
                                not body.feedback.strip()
                                or not (
                                    await classify(
                                        "Travel itinerary revision: " + body.feedback,
                                        revision=True,
                                    )
                                ).allowed
                            ):
                                raise HTTPException(
                                    422, "Describe a safe itinerary change."
                                )
                        value = Command(resume=body.model_dump(exclude={"thread_id"}))
                if value is not None or retry_node:
                    await g.ainvoke(value, cfg)
                    snap = await g.aget_state(cfg)
                s = snap.values
                if not s:
                    raise HTTPException(404, "Trip not found.")
                pending = bool(snap.interrupts)
                response.headers["X-Revision"] = str(s.get("revision_count", 0))
                if pending:
                    response.headers["ETag"] = snap.interrupts[0].id
                agents = s.get("selected_agents")
                if value is not None:
                    for line in s.get("trace", [])[
                        len(before.values.get("trace", [])) if before else 0 :
                    ]:
                        logger.info("thinkaway %s", line)
                return PlanResponse(
                    thread_id=tid,
                    status="awaiting_approval" if pending else s["status"],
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
async def plan(body: Plan, response: Response) -> PlanResponse:
    return await execute(body.thread_id or uuid4(), response, body)


@app.post("/api/resume")
async def resume(
    body: Resume, response: Response, if_match: str | None = Header(None)
) -> PlanResponse:
    return await execute(body.thread_id, response, body, if_match)


@app.get("/api/state/{thread_id}")
async def state(thread_id: UUID, response: Response) -> PlanResponse:
    return await execute(thread_id, response)
