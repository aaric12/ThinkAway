import itertools

import pytest
from provider_tools import TOOLS

from app.graph import (
    PARALLEL,
    after_budget,
    after_collect,
    after_supervisor,
    build_graph,
)
from app.nodes.supervisor import ORDER, repair

GOA = "Plan a 4 day trip to Goa from Delhi in March, budget 40000, 2 people, beaches and food"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "q,expected",
    [
        (GOA, ORDER),
        ("What is the weather in Manali next week?", ["weather"]),
        ("Cheap hotels in Pune for 2 nights", ["hotel"]),
        (
            "How much would 5 days in Kerala from Mumbai cost?",
            ["flight", "hotel", "budget"],
        ),
        ("Plan a trip (no destination)", []),
    ],
)
async def test_routes(q, expected):
    g = build_graph(TOOLS)
    s = await g.ainvoke({"user_query": q})
    if expected:
        assert s["selected_agents"] == expected and not s["errors"]
        assert len(s["trace"]) == 2 + len(set(expected) - {"itinerary"})
    else:
        assert s["status"] == "clarify"
    assert "supervisor" in g.get_graph().draw_mermaid()


def test_routes_all():
    assert repair(["budget"], "") == ["flight", "hotel", "budget"]
    for mask in itertools.product([False, True], repeat=5):
        names = list(itertools.compress(ORDER, mask))
        s = {"selected_agents": names}
        end = "itinerary" if mask[4] else "final_response"
        assert after_budget(s) == end
        assert after_collect(s) == ("budget" if mask[3] else end)
        assert after_supervisor(s) == (
            [a for a in names if a in PARALLEL] or after_collect(s)
        )


@pytest.mark.asyncio
async def test_migrated_baseline():
    state = await build_graph(TOOLS).ainvoke(
        {"user_query": "Plan 3 days in Goa from Delhi, budget 35000"}
    )
    assert state["selected_agents"] == ORDER
    assert state["budget"]["budget_inr"] == 35000 and not state["errors"]
    assert all(
        h in state["final_response"]
        for h in ["Flights", "Hotels", "Weather", "Budget", "Day 3"]
    )


@pytest.mark.asyncio
async def test_invalid_duration():
    state = await build_graph(TOOLS).ainvoke(
        {"user_query": "Plan a 9999 day trip to Goa from Delhi"}
    )
    assert state["status"] == "clarify" and "flights" not in state


@pytest.mark.asyncio
async def test_selective_trip_and_exclusions():
    assert repair(["budget"], "without flights or hotels") == ["budget"]
    state = await build_graph(TOOLS).ainvoke(
        {"user_query": "Weather only for my trip to Paris tomorrow"}
    )
    assert state["selected_agents"] == ["weather"]
    assert state["constraints"]["destination"] == "Paris"
    assert state["status"] == "completed"


@pytest.mark.asyncio
async def test_one_way():
    q = "One way flight from Delhi to Goa tomorrow"
    state = await build_graph(TOOLS).ainvoke({"user_query": q})
    assert state["selected_agents"] == ["flight"]
    assert state["flights"]["total_price_inr"] < 3000
