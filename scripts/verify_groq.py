"""Opt-in live inference on synthetic input, real stdio MCP and simulated travel data."""

import asyncio
from uuid import uuid4

from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import build_graph
from app.mcp_client import build_client
from app.nodes.guardrail import classify
from common.config import settings
from common.observability import _client, flush, span, synthetic_runs
from common.llm import ModelError


async def verify():
    with synthetic_runs() as ids:
        await run_trip()
    if settings.LANGSMITH_TRACING:
        if not ids:
            raise SystemExit(
                "Tracing requested but no runs recorded. Check LangSmith configuration."
            )
        await verify_hosted(ids)


async def verify_hosted(ids):
    client = _client()
    project = await asyncio.to_thread(
        client.read_project, project_name=settings.LANGSMITH_PROJECT
    )
    for delay in (1, 3, 6):
        await asyncio.sleep(delay)
        found = {
            str(run.id): run.name
            async for run in client.runs.query(
                project_ids=[str(project.id)],
                ids=list(ids),
                selects=["ID", "NAME"],
                timeout=8,
            )
        }
        if found == ids:
            print(f"Confirmed {len(ids)} synthetic runs in LangSmith.")
            return
    raise SystemExit("Hosted trace readback incomplete.")


async def run_trip():
    if not (
        settings.LLM_PROVIDER == "groq"
        and settings.GROQ_API_KEY.strip()
        and settings.USE_MOCK_DATA
        and settings.MCP_TRANSPORT == "stdio"
    ):
        raise SystemExit(
            "Requires LLM_PROVIDER=groq, GROQ_API_KEY, USE_MOCK_DATA=true and MCP_TRANSPORT=stdio."
        )
    async with build_client().session("tripmate") as session:
        graph = build_graph(await load_mcp_tools(session), InMemorySaver())
        config = {"configurable": {"thread_id": str(uuid4())}}
        with span("trip_plan", root=True):
            state = await graph.ainvoke(
                {
                    "user_query": "Plan a full 2 day trip from Delhi to Goa for one person with flights, hotel, weather, budget INR 500 and daily itinerary."
                },
                config,
            )
        if (
            not state.get("itinerary")
            or not state["guardrail"]["allowed"]
            or set(state["selected_agents"])
            != {"flight", "hotel", "weather", "budget", "itinerary"}
            or state.get("errors")
            or state["budget"]["total_inr"]
            != sum(state["budget"]["breakdown"].values())
            or not state["budget"]["suggestions"]
        ):
            raise SystemExit("Draft, routing, tool data or budget verification failed.")
        print("Guardrail, supervisor, MCP tools, budget and draft passed.")
        feedback = "Add a sunrise beach walk on day 1."
        with span("revision_guardrail", root=True):
            if not (
                await classify("Travel itinerary revision: " + feedback, revision=True)
            ).allowed:
                raise SystemExit("Revision guardrail failed.")
        with span("trip_revise", root=True):
            revised = await graph.ainvoke(
                Command(resume=dict(action="revise", feedback=feedback)), config
            )
        if (
            revised["itinerary"] == state["itinerary"]
            or revised.get("revision_count") != 1
            or revised["trace"] != state["trace"]
        ):
            raise SystemExit("Revision verification failed.")
        with span("trip_approve", root=True):
            final = await graph.ainvoke(Command(resume=dict(action="approve")), config)
        if (
            not final.get("approved")
            or revised["itinerary"] not in final["final_response"]
        ):
            raise SystemExit("Final plan verification failed.")
        await flush()
        print("Revision without refetch, approval and final response passed.")


if __name__ == "__main__":

    try:
        asyncio.run(verify())
    except ModelError as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit(f"Live check failed ({type(exc).__name__}).") from None
