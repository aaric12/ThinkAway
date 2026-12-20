import asyncio,logging
from contextlib import asynccontextmanager,AsyncExitStack
from common.config import settings
from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langchain_mcp_adapters.tools import load_mcp_tools
from part2_mcp.mcp_client import build_client
from .graph import build_graph


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        try:
            async with asyncio.timeout(15):
                saver=await stack.enter_async_context(AsyncPostgresSaver.from_conn_string(settings.DATABASE_URL))
                await saver.setup()
        except Exception:
            raise RuntimeError("PostgreSQL unavailable. Check DATABASE_URL.") from None
        app.state.graph=None
        try:
            session=await stack.enter_async_context(build_client().session("tripmate"))
            tools=await asyncio.wait_for(load_mcp_tools(session),settings.TOOL_TIMEOUT_SECONDS)
        except Exception:
            logging.error("MCP unavailable")
        else:
            app.state.graph=build_graph(tools,saver)
        yield


app=FastAPI(lifespan=lifespan)

from typing import Literal
from uuid import UUID,uuid4
from fastapi import HTTPException,Request,Response,Header
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel,Field
from langgraph.types import Command
from langchain_core.messages import HumanMessage
from common.schemas import TripConstraints,BudgetResult

templates=Jinja2Templates(directory="app/templates")
app.mount("/static",StaticFiles(directory="app/static"),name="static")
locks=[asyncio.Lock() for _ in range(128)]


class Plan(BaseModel):
    query:str=Field(min_length=1,max_length=2000)
    thread_id:UUID|None=None


class Resume(BaseModel):
    thread_id:UUID
    action:Literal["approve","revise"]
    feedback:str=Field(default="",max_length=2000)


class PlanResponse(BaseModel):
    thread_id:str
    status:Literal["blocked","clarify","awaiting_approval","completed","error"]
    message:str
    draft:str|None=None
    budget:BudgetResult|None=None
    constraints:TripConstraints|None=None
    routing:dict|None=None
    errors:list[str]=Field(default_factory=list)


@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return JSONResponse({"detail":"Check the request fields and length."},422)


@app.get("/")
async def home(request:Request):
    return templates.TemplateResponse(request=request,name="index.html")


@app.get("/health")
async def health():
    if not app.state.graph:
        return JSONResponse({"status":"unavailable"},503)
    return {"status":"ok"}


async def execute(uid,response,body=None,version=None):
    tid=str(uid)
    cfg=dict(configurable=dict(thread_id=tid),metadata=dict(thread_id=tid,app="tripmate"),tags=["tripmate"],run_name="trip_plan")
    g=app.state.graph
    lock=locks[uid.int%len(locks)]
    try:
        async with asyncio.timeout(120):
            before=await g.aget_state(cfg) if isinstance(body,Resume) else None
            async with lock:
                snap=await g.aget_state(cfg)
                value=None
                if isinstance(body,Plan):
                    if body.thread_id and snap.values.get("status")!="clarify":
                        raise HTTPException(404,"No open clarification.")
                    value=dict(user_query=body.query,messages=[HumanMessage(body.query)],revision_count=0,errors=[],trace=[])
                elif isinstance(body,Resume):
                    if not before.interrupts:
                        raise HTTPException(404,"No pending draft.")
                    if snap.interrupts and before.interrupts[0].id==snap.interrupts[0].id and (not version or version==snap.interrupts[0].id):
                        value=Command(resume=body.model_dump(exclude={"thread_id"}))
                if value is not None:
                    await g.ainvoke(value,cfg)
                    snap=await g.aget_state(cfg)
                s=snap.values
                if not s: raise HTTPException(404,"Trip not found.")
                pending=bool(snap.interrupts)
                response.headers["X-Revision"]=str(s.get("revision_count",0))
                if pending: response.headers["ETag"]=snap.interrupts[0].id
                agents=s.get("selected_agents")
                for line in s.get("trace",[]): logging.info("%s",line)
                return PlanResponse(thread_id=tid,status="awaiting_approval" if pending else s["status"],
                    message="Review your draft" if pending else s["final_response"],
                    draft=s["itinerary"] if pending else None,budget=s.get("budget"),
                    constraints=s.get("constraints"),errors=s.get("errors",[]),
                    routing=dict(selected_agents=agents,reason=s["routing_reason"]) if agents else None)
    except HTTPException: raise
    except Exception as exc:
        import traceback
        logging.error("Planning failure %s %s",type(exc).__name__,[(f.name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        return PlanResponse(thread_id=tid,status="error",message="Planning is temporarily unavailable. Please retry.")


@app.post("/api/plan")
async def plan(body:Plan,response:Response)->PlanResponse:
    return await execute(body.thread_id or uuid4(),response,body)


@app.post("/api/resume")
async def resume(body:Resume,response:Response,if_match:str|None=Header(None))->PlanResponse:
    return await execute(body.thread_id,response,body,if_match)


@app.get("/api/state/{thread_id}")
async def state(thread_id:UUID,response:Response)->PlanResponse:
    return await execute(thread_id,response)
