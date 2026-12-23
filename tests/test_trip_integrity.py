"""Cross-boundary checks with synthetic fares and local tool doubles."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from provider_tools import TOOLS

from app.graph import build_graph
from app.nodes import agents, supervisor
from common.airports import departure
from common.config import Settings
from common.providers import flights, geo, weather
from common.schemas import SupervisorPlan, TripConstraints

REQUEST = (
    "Plan a trip from Delhi to Ziro Valley, Arunachal Pradesh, January 20–25, 2027. "
    "2 travelers. Total budget INR 75000. Photography, Apatani culture, "
    "traditional architecture, handicrafts and vegetarian food. "
    "Clearly distinguish verified information from estimates."
)


def replacement(name, **kwargs):
    tool = MagicMock(name=name)
    tool.name = name
    tool.ainvoke = AsyncMock(**kwargs)
    return tool


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["skip flights", "GAU"])
async def test_remote_review_preserves_destination_and_stay(reply):
    hotel = replacement(
        "search_hotels",
        wraps=next(t for t in TOOLS if t.name == "search_hotels").ainvoke,
    )
    graph = build_graph([hotel, *TOOLS], InMemorySaver())
    cfg = {"configurable": {"thread_id": str(uuid4())}}
    first = await graph.ainvoke({"user_query": REQUEST}, cfg)
    c = first["constraints"]
    assert (c["origin"], c["destination"], c["travelers"], c["budget_inr"]) == (
        "Delhi",
        "Ziro Valley, Arunachal Pradesh",
        2,
        75000,
    )
    assert (c["start_date"], c["end_date"], c["num_days"]) == (
        "2027-01-20",
        "2027-01-25",
        6,
    )
    assert first["status"] == "clarify" and "arrival airport" in first["final_response"]
    assert first["hotels"]["options"] and first["hotels"]["nights"] == 5
    draft = await graph.ainvoke({"user_query": reply}, cfg)
    assert draft["__interrupt__"] and draft["hotels"] == first["hotels"]
    assert draft["constraints"]["destination"] == c["destination"]
    if reply == "GAU":
        assert (
            "DEL" in draft["flights"]["searched_route"]
            and "GAU" in draft["flights"]["searched_route"]
        )
        assert "onward ground transfer" in draft["budget"]["missing_costs"]
    else:
        assert "flights / intercity travel" in draft["budget"]["missing_costs"]
    b = draft["budget"]
    assert b["partial"] and b["within_budget"] is None and b["difference_inr"] is None
    assert b["total_inr"] == sum(b["breakdown"].values()) == 2 * b["per_person_inr"]
    assert b["breakdown"]["hotel"] == first["hotels"]["total_price_inr"]
    revised = await graph.ainvoke(
        Command(resume={"action": "revise", "feedback": "more photography on day 3"}),
        cfg,
    )
    assert revised["budget"] == b and revised["itinerary"].count("## Day ") == 6
    final = await graph.ainvoke(Command(resume={"action": "approve"}), cfg)
    text = final["final_response"]
    assert "5 hotel nights" in text and "Partial estimate" in text
    assert "under budget" not in text and "Dibrugarh" not in text
    assert f'{b["total_inr"]:,.2f}' in text and "Departure ·" in text
    assert hotel.ainvoke.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phrase",
    [
        "Clearly distinguish verified information from estimates.",
        "Separate facts from assumptions. I want to see traditional homes.",
        "Use prices from reliable sources. I prefer to travel light.",
        "Compare prices to my budget. Do not invent travel times.",
    ],
)
async def test_non_geographic_prepositions(phrase):
    s = await supervisor.supervisor(
        {"user_query": f"Plan a trip from Delhi to Leh, Ladakh. {phrase}"}
    )
    assert s["constraints"]["origin"] == "Delhi"
    assert s["constraints"]["destination"] == "Leh, Ladakh"
    assert departure(phrase, "Estimates")[1] is None


@pytest.mark.asyncio
async def test_bad_model_interpretation_is_not_evidence(monkeypatch):
    model = SupervisorPlan(
        constraints=TripConstraints(
            origin="Estimates",
            destination="Dibrugarh",
            num_days=7,
            budget_inr=40000,
            assumptions=["Dibrugarh is two hours away"],
            notes="6 nights",
        ),
        selected_agents=["itinerary"],
        reasoning="unverified",
    )
    monkeypatch.setattr(supervisor, "ask", AsyncMock(return_value=model))
    monkeypatch.setattr(
        agents,
        "ask",
        AsyncMock(
            return_value="## Day 1 - Mystery Palace\nFly to Dibrugarh. Two-hour transfer. 6 nights. Total INR 40000."
        ),
    )
    q = "Plan a trip. Origin: Delhi. Destination: Ziro Valley, Arunachal Pradesh. Dates: January 20–25, 2027. Travelers: 2. Total budget: INR 75000. Clearly distinguish verified information from estimates."
    s = await supervisor.supervisor({"user_query": q})
    c = s["constraints"]
    assert (
        c["origin"],
        c["destination"],
        c["travelers"],
        c["num_days"],
        c["budget_inr"],
    ) == ("Delhi", "Ziro Valley, Arunachal Pradesh", 2, 6, 75000)
    assert not c["assumptions"] and not c["notes"]
    s.update(await agents.itinerary(s))
    s.update(
        selected_agents=["itinerary"],
        budget=agents.calculate(
            {**s, "hotels": {"total_price_inr": 40900}}, {}
        ).model_dump(),
    )
    msg = (await agents.final_response(s))["final_response"]
    assert "44,990.00" in msg and "22,495.00" in msg and "5 nights" in msg
    assert not any(
        x in msg
        for x in ("40000", "6 nights", "Mystery Palace", "Dibrugarh", "Two-hour")
    )


@pytest.mark.asyncio
async def test_separate_ground_and_air_endpoints():
    s = await build_graph(TOOLS).ainvoke(
        {
            "user_query": "Plan a trip from Noida departing Delhi to Mumbai then drive to Alibag, Maharashtra."
        }
    )
    c = s["constraints"]
    assert [
        c[k] for k in ("starting_city", "origin", "arrival_airport", "destination")
    ] == ["Noida", "Delhi", "Mumbai", "Alibag, Maharashtra"]
    assert "DEL → BOM" in s["flights"]["options"][0]["route"]
    assert len(s["budget"]["missing_costs"]) == 2
    assert "Alibag" in s["hotels"]["request"]["destination"]
    assert "Alibag" in s["weather"]["request"]["destination"]


@pytest.mark.asyncio
async def test_ambiguous_airports_do_not_trigger_fare_search(monkeypatch):
    monkeypatch.setattr(flights, "settings", Settings(USE_MOCK_DATA=False))
    lookup = AsyncMock(
        return_value={
            "suggestions": [
                {
                    "name": "Hill Town, North",
                    "id": "parent",
                    "airports": [
                        {"city": "Elsewhere", "city_id": "wrong", "id": "BAD"},
                        {"city": "Gateway", "city_id": "parent", "id": "ABC"},
                    ],
                }
            ]
        }
    )
    monkeypatch.setattr(flights, "serp", lookup)
    data = await flights.search_flights(
        "Delhi", "Hill Town, North", str(date.today() + timedelta(days=10))
    )
    assert data == {
        "error": "airport_confirmation",
        "field": "arrival_airport",
        "candidates": ["ABC"],
    }
    lookup.assert_awaited_once_with("google_flights_autocomplete", q="Hill Town, North")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,region,country",
    [
        ("Ziro", "Arunachal Pradesh", "India"),
        ("Spiti", "Himachal Pradesh", "India"),
        ("São Luís", "Maranhão", "Brazil"),
        ("Bø", "Nordland", "Norway"),
    ],
)
async def test_regional_proxy_weather(monkeypatch, name, region, country):
    cfg = Settings(USE_MOCK_DATA=False)
    for module in (geo, weather):
        monkeypatch.setattr(module, "settings", cfg)
    row = dict(
        name=name,
        admin1=region,
        country=country,
        latitude=17.5,
        longitude=25.1,
        timezone="UTC",
    )
    lookup = AsyncMock(
        side_effect=[
            {},
            {"results": [{**row, "admin1": "Wrong"}, {**row, "latitude": 999}, row]},
        ]
    )
    monkeypatch.setattr(geo, "fetch", lookup)

    async def archive(url, **params):
        assert "archive" in url and params["latitude"] == 17.5
        return {
            "daily": {
                "time": [str(params["start_date"])],
                "temperature_2m_min": [9],
                "temperature_2m_max": [16],
                "precipitation_sum": [0],
            }
        }

    monkeypatch.setattr(weather, "fetch", archive)
    day = str(date.today() + timedelta(days=100))
    result = await weather.get_weather(f"{name} Valley, {region}, {country}", day, day)
    assert lookup.await_count == 2
    assert result["source"] == "climatology" and result["daily"][0]["date"] == day
    assert all(
        x in result["notes"]
        for x in (
            "proxy",
            "historical climate estimate",
            "not a forecast",
            "Open-Meteo",
        )
    )


@pytest.mark.asyncio
async def test_ambiguous_or_invalid_coordinates(monkeypatch):
    monkeypatch.setattr(geo, "settings", Settings(USE_MOCK_DATA=False))
    row = dict(name="Springfield", country="United States", latitude=40, longitude=-90)
    for rows in (
        [row, {**row, "longitude": -95}],
        [{**row, "longitude": float("nan")}],
        [],
    ):
        monkeypatch.setattr(geo, "fetch", AsyncMock(return_value={"results": rows}))
        with pytest.raises(ValueError):
            await geo.geocode_destination("Springfield, USA")


@pytest.mark.asyncio
async def test_independent_failures_keep_valid_group_hotel():
    graph = build_graph(
        [
            replacement("search_flights", side_effect=TimeoutError()),
            replacement("get_weather", return_value={"daily": []}),
            *TOOLS,
        ]
    )
    result = await graph.ainvoke(
        {
            "user_query": "Plan a trip from Delhi to Goa for 2 travelers, budget INR 75000."
        }
    )
    assert result["hotels"]["options"] and result["budget"]["partial"]
    assert result["budget"]["within_budget"] is None
    assert "flight data unavailable" in result["final_response"]
    assert "weather data unavailable" in result["final_response"]


@pytest.mark.asyncio
async def test_weather_clarification_retains_request():
    tool = replacement("get_weather", return_value={"error": "location_confirmation"})
    graph = build_graph([tool, *TOOLS], InMemorySaver())
    cfg = {"configurable": {"thread_id": str(uuid4())}}
    first = await graph.ainvoke({"user_query": "Weather in Springfield"}, cfg)
    assert first["status"] == "clarify" and "region" in first["final_response"]
    tool.ainvoke.return_value = None
    tool.ainvoke.side_effect = next(t for t in TOOLS if t.name == "get_weather").ainvoke
    second = await graph.ainvoke({"user_query": "Springfield, Illinois, USA"}, cfg)
    assert second["weather"]["daily"]
    assert (
        tool.ainvoke.call_args.args[0]["destination"].casefold()
        == "springfield, illinois, usa"
    )


@pytest.mark.asyncio
async def test_ambiguous_arrival():
    state = await supervisor.supervisor(
        {"user_query": "Flights from Delhi to Paris or Lyon"}
    )
    assert state["clarification_field"] == "destination"


@pytest.mark.asyncio
async def test_registration_prompt_partial_weather_approval():
    query = "Plan a 4 day trip from Delhi to Mumbai for 2 adults from 2027-01-19 to 2027-01-22, round trip flights, hotel, weather, budget INR 150000 and day by day itinerary."
    tool = replacement(
        "get_weather", return_value={"error": "provider_limit", "reason": "external"}
    )
    graph = build_graph([tool, *TOOLS], InMemorySaver())
    cfg = {"configurable": {"thread_id": str(uuid4())}}
    s = await graph.ainvoke({"user_query": query}, cfg)
    assert s.get("__interrupt__"), (
        s.get("status"),
        s.get("final_response"),
        s.get("selected_agents"),
    )
    assert "external" in s["weather"]["summary"].lower()
    assert not s["weather"]["daily"]
    result = await graph.ainvoke(Command(resume={"action": "approve"}), cfg)
    assert result["status"] == "completed" and result["itinerary"]
    assert "unavailable" in result["final_response"]


def test_unconfirmed_hotel_fees_prevent_full_budget_claim():
    state = {
        "constraints": {"num_days": 3, "travelers": 2, "budget_inr": 30000},
        "flights": {"total_price_inr": 5000},
        "hotels": {
            "total_price_inr": 6000,
            "options": [{"rate_note": "Tax and fee inclusion unconfirmed"}],
        },
    }
    b = agents.calculate(
        state,
        dict(
            food_per_person_per_day=100,
            transport_per_day=200,
            activities_per_person_per_day=100,
        ),
    )
    assert b.partial and b.within_budget is None and b.difference_inr is None
    assert b.total_inr == 14080


@pytest.mark.asyncio
async def test_live_agent_rejects_simulated_weather(monkeypatch):
    monkeypatch.setattr(
        agents, "settings", Settings(LLM_PROVIDER="demo", USE_MOCK_DATA=False)
    )
    s = await agents.domain("weather", TOOLS)(
        {
            "constraints": dict(
                origin="Delhi",
                destination="Mumbai",
                start_date="2027-01-19",
                end_date="2027-01-20",
                num_days=2,
                travelers=2,
            )
        }
    )
    assert s["errors"] and not s["weather"]["daily"]
