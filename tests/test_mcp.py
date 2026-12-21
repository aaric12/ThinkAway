import asyncio
from datetime import date

import pytest
from langchain_mcp_adapters.tools import load_mcp_tools

from app.graph import build_graph
from app.mcp_client import build_client
from common.parse import parse


def test_extract():
    today = date(2026, 12, 20)
    c = parse("somewhere near Goa, long weekend, 25k", today)
    assert c.destination == "Goa, India" and c.budget_inr == 25000
    assert parse("next month 1.5 lakh", today).start_date == "2027-01-01"
    assert parse("next month 1.5 lakh", today).budget_inr == 150000
    assert parse("₹45000 in March", today).budget_inr == 45000


@pytest.mark.asyncio
async def test_overlap():
    async with build_client().session("tripmate") as session:
        tools = await load_mcp_tools(session)
        assert len(tools) >= 5
        barrier = asyncio.Barrier(3)

        class Probe:
            def __init__(self, t):
                self.name = t.name
                self.t = t

            async def ainvoke(self, *args, **kwargs):
                if self.name != "get_local_costs":
                    await asyncio.wait_for(barrier.wait(), 2)
                return await self.t.ainvoke(*args, **kwargs)

        s = await build_graph([Probe(t) for t in tools]).ainvoke(
            {"user_query": "Goa trip to Goa from Delhi"}
        )
        assert (
            not s["errors"]
            and len(s["trace"]) == 6
            and "Demo Air" in s["final_response"]
        )


def test_multiple_places_and_dates():
    c = parse(
        "Plan a trip to Goa and Pune from Delhi 2027-01-01 to 2027-01-04 budget ₹42,500"
    )
    assert c.destination == "Goa, India" and "pune" in c.notes
    assert c.num_days == 4 and c.budget_inr == 42500


@pytest.mark.asyncio
async def test_discover_after_restart():
    client = build_client()
    config = client.connections["tripmate"]
    assert config["env"]["PYTHON_DOTENV_DISABLED"] == "1"
    assert not set(config["env"]) & {
        "DATABASE_URL",
        "OPENAI_API_KEY",
        "GROQ_API_KEY",
        "LANGSMITH_API_KEY",
    }
    async with client.session("tripmate") as session:
        original = {tool.name for tool in await load_mcp_tools(session)}
    assert original == {
        "search_flights",
        "search_hotels",
        "get_weather",
        "get_local_costs",
        "geocode_destination",
    }
    # Restart in a separate process with an extra tool, without editing the production server.
    config["args"] = [
        "-c",
        """from mcp_server.server import mcp
@mcp.tool()
async def probe() -> str:
    return "ready"
mcp.run(transport="stdio")
""",
    ]
    async with client.session("tripmate") as session:
        discovered = {tool.name for tool in await load_mcp_tools(session)}
        assert discovered == original | {"probe"}
