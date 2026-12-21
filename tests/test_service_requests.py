"""Service-specific routing must produce useful results before reporting success."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from accounts_helper import register
from provider_tools import TOOLS
from app.graph import build_graph
from app.main import app, agent_steps
from app.nodes import supervisor
from app.nodes.agents import final_response
from common.schemas import SupervisorPlan, TripConstraints

QUERY = "Find a flight from Bhilai to Bengaluru from Raipur."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query,start,code",
    [
        (QUERY, "Bhilai", "RPR → BLR"),
        ("Find flights from Raipur to Bengaluru.", None, "RPR → BLR"),
        (
            "I live in Bhilai; find a flight departing Raipur to Mumbai.",
            "Bhilai",
            "RPR → BOM",
        ),
        ("Find a flight from Noida to Pune from Delhi.", "Noida", "DEL → PNQ"),
        (
            "I live in Noida; find flights departing from Delhi to Chennai.",
            "Noida",
            "DEL → MAA",
        ),
    ],
)
async def test_explicit_service_overrides_omitted_selection(
    monkeypatch, query, start, code
):
    model = SupervisorPlan(
        selected_agents=[],
        constraints=TripConstraints(destination="Bengaluru"),
        reasoning="No flight",
    )
    monkeypatch.setattr(supervisor, "ask", AsyncMock(return_value=model))
    original = next(t for t in TOOLS if t.name == "search_flights")
    tool = MagicMock()
    tool.name = original.name
    tool.ainvoke = AsyncMock(wraps=original.ainvoke)
    s = await build_graph([tool]).ainvoke({"user_query": query})
    assert s["guardrail"]["allowed"] and s["selected_agents"] == ["flight"]
    assert s["status"] == "completed" and code in s["final_response"]
    assert s["constraints"]["starting_city"] == start
    assert not s["constraints"]["num_days"] and not s["constraints"]["style"]
    assert (
        "Practical tips" not in s["final_response"]
        and "days in" not in s["final_response"]
    )
    assert tool.ainvoke.await_count == 1
    args = tool.ainvoke.await_args.args[0]
    assert args["origin"] == s["constraints"]["origin"] and "return_date" not in args
    assert "starting_city" not in args
    steps = agent_steps(s)
    assert steps["flight"] == "Complete" and steps["hotel"] == "Skipped"


def test_airport_answer_after_restart():
    with TestClient(app) as c:
        register(c)
        first = c.post(
            "/api/plan",
            json={
                "query": "Find flights from Bhilai to Bengaluru on 2035-02-10 for 2 adults."
            },
        ).json()
        assert (
            first["status"] == "clarify"
            and first["steps"]["flight"] == "Clarification required"
        )
        assert first["constraints"]["starting_city"] == "Bhilai"
        cookies = c.cookies
    with TestClient(app, cookies=cookies, headers={"X-ThinkAway": "1"}) as c:
        answer = c.post(
            "/api/plan", json={"thread_id": first["thread_id"], "query": "Raipur"}
        ).json()
        assert answer["status"] == "completed"
        assert answer["constraints"]["origin"] == "Raipur"
        assert answer["constraints"]["travelers"] == 2
        assert answer["constraints"]["start_date"] == "2035-02-10"
        assert answer["constraints"]["starting_city"] == "Bhilai"
        assert "RPR → BLR" in answer["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "Find flights from Mumbai or Delhi to Bengaluru.",
        "Find a flight from Chennai from Mumbai to Delhi.",
        "Find flights from Pune to Bengaluru from Delhi or Raipur.",
    ],
)
async def test_ambiguous_departures(query):
    s = await build_graph([]).ainvoke({"user_query": query})
    assert s["status"] == "clarify" and "departure airport" in s["final_response"]
    assert "flights" not in s


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply,status",
    [
        (None, "Failed"),
        (TimeoutError(), "Failed"),
        ({"error": "provider failure"}, "Failed"),
        (
            {
                "currency": "INR",
                "source": "mock",
                "departure_id": "RPR",
                "arrival_id": "BLR",
                "options": [],
            },
            "Unavailable",
        ),
    ],
)
async def test_no_success_without_flights(reply, status):
    tool = MagicMock()
    tool.name = "search_flights"
    tool.ainvoke = AsyncMock(side_effect=[reply])
    s = await build_graph([tool]).ainvoke({"user_query": QUERY})
    assert s["status"] == "clarify" and agent_steps(s)["flight"] == status
    assert "Practical tips" not in s["final_response"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query,service",
    [
        ("Weather in Delhi", "weather"),
        ("Find hotels in Pune", "hotel"),
        (QUERY, "flight"),
        ("How much does a trip to Goa from Delhi cost?", "budget"),
    ],
)
async def test_missing_mcp_tools(query, service):
    s = await build_graph([]).ainvoke({"user_query": query})
    assert s["status"] != "completed" and agent_steps(s)[service] == "Failed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "selected", [[], ["flight"], ["weather"], ["hotel"], ["itinerary"], ["budget"]]
)
async def test_final_rejects_absent_results(selected):
    result = await final_response({"selected_agents": selected, "constraints": {}})
    assert result["status"] == "clarify"


@pytest.mark.parametrize("selected", [[], ["flight"], ["hotel"]])
def test_old_false_completion_cannot_be_restored_as_success(selected):
    from app.main import checked_state

    stale = {
        "user_query": QUERY,
        "selected_agents": selected,
        "status": "completed",
        "final_response": "Practical tips",
        "flights": {"options": []},
    }
    restored = checked_state(stale)
    assert restored["status"] == "clarify"
    assert "Practical tips" not in restored["final_response"]
    assert stale["status"] == "completed"
