"""Offline regression tests for live-mode requests. Never use a developer key."""

import asyncio
from collections import OrderedDict, deque
from datetime import date, timedelta, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from accounts_helper import register
from provider_tools import TOOLS

from app import main
from app.nodes.agents import domain, final_response
from common import providers as api
from common.config import Settings
from common.providers import flights, geo, hotels, weather


@pytest.fixture
def live(monkeypatch):
    cfg = Settings(USE_MOCK_DATA=False, SERPAPI_KEY="fixture", LIVE_PLANS_PER_10_MIN=1)
    for module in (api, flights, geo, hotels, weather):
        monkeypatch.setattr(module, "settings", cfg)
    monkeypatch.setattr(api, "_cache", OrderedDict())
    monkeypatch.setattr(api, "_windows", dict(serp=deque(), weather=deque()))
    monkeypatch.setattr(api, "_cooldown", {})
    calls = []

    def respond(payload, code=200):
        async def get(self, url, params):
            calls.append(params)
            await asyncio.sleep(0)
            return httpx.Response(code, request=httpx.Request("GET", url), json=payload)

        monkeypatch.setattr(httpx.AsyncClient, "get", get)

    return calls, respond


def state():
    return dict(
        user_query="Plan a trip",
        constraints=dict(
            origin="Delhi",
            destination="Mumbai",
            start_date="2035-01-19",
            end_date="2035-01-22",
            travelers=2,
            num_days=4,
            style="mid",
            budget_inr=40000,
            assumptions=[],
            interests=[],
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("one_way", [True, False])
async def test_flight_party_price_and_cache(live, one_way):
    calls, respond = live
    segment = dict(
        airline="Carrier",
        flight_number="AB 111",
        departure_airport=dict(id="DEL", time="2035-01-19 11:00"),
        arrival_airport=dict(id="BOM", time="2035-01-19 13:25"),
    )
    respond(
        dict(
            best_flights=[{}, dict(flights=[segment], total_duration=145, price=12123)],
            search_parameters=dict(currency="INR", adults=2),
        )
    )
    s = state()
    if one_way:
        s["user_query"] = "one-way flights"
    run = domain("flight", TOOLS)
    results = await asyncio.gather(run(s), run(s))
    f = results[0]["flights"]
    assert len(calls) == 1 and f == results[1]["flights"]
    params = calls[0]
    assert params["departure_id"] == "DEL" and params["arrival_id"] == "BOM"
    assert params["currency"] == "INR" and params["adults"] == 2
    assert params["type"] == (2 if one_way else 1)
    assert params.get("return_date") == (None if one_way else "2035-01-22")
    assert f["options"][0]["price_per_person_inr"] == 6061.5
    assert f["total_price_inr"] == 12123 and f["retrieved_at"]
    text = (await final_response({**s, "flights": f}))["final_response"]
    assert "SerpApi Google Flights" in text and f["retrieved_at"] in text


@pytest.mark.asyncio
async def test_hotel_price_basis_and_preference(live):
    calls, respond = live
    respond(
        dict(
            properties=[
                dict(name="Missing price", overall_rating=5),
                dict(
                    name="Stay",
                    overall_rating=4.8,
                    address="Market Street",
                    rate_per_night={"extracted_lowest": 3000},
                    total_rate={
                        "extracted_after_taxes_fees": 10001,
                        "extracted_before_taxes_fees": 9000,
                    },
                ),
                dict(
                    name="Budget",
                    overall_rating=4,
                    rate_per_night={"extracted_lowest": 1800},
                ),
                dict(
                    name="Expensive",
                    overall_rating=5,
                    total_rate={"extracted_lowest": 25000},
                ),
            ]
        )
    )
    s = state()
    run = domain("hotel", TOOLS)
    h = (await run(s))["hotels"]
    assert calls[0]["adults"] == 2 and calls[0]["check_out_date"] == "2035-01-22"
    assert h["total_price_inr"] == 10001 and h["nights"] == 3
    assert h["options"][0]["area"] == "Market Street"
    assert "Includes taxes" in h["options"][0]["rate_note"]
    assert h["options"][0]["price_per_night_inr"] == pytest.approx(10001 / 3)
    s["constraints"]["style"] = "budget"
    cheap = (await run(s))["hotels"]
    assert cheap["total_price_inr"] == 5400 and len(calls) == 1
    assert "unconfirmed" in cheap["options"][0]["rate_note"]


@pytest.mark.asyncio
async def test_no_simulation_on_missing_key_or_currency_mismatch(live, monkeypatch):
    calls, respond = live
    respond({"search_parameters": {"currency": "USD"}})
    result = await domain("flight", TOOLS)(state())
    assert result["errors"] and not result["flights"]["options"]
    monkeypatch.setattr(api, "settings", Settings(USE_MOCK_DATA=False))
    result = await domain("hotel", TOOLS)(state())
    assert result["errors"] and not result["hotels"]["options"] and len(calls) == 1


@pytest.mark.asyncio
async def test_provider_cooldown(live):
    calls, respond = live
    respond({}, 429)
    for city in ("Delhi", "Mumbai"):
        with pytest.raises(api.ExternalLimit):
            await api.serp("google_hotels", q=city)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_cache_expiry_and_quota(live, monkeypatch):
    calls, respond = live
    respond({"properties": []})
    monkeypatch.setattr(
        api,
        "settings",
        api.settings.model_copy(
            update={"SERPAPI_PER_MINUTE": 1, "SEARCH_CACHE_SECONDS": 10}
        ),
    )
    for second in (0, 9, 11, 61):
        monkeypatch.setattr(api, "monotonic", lambda: second)
        if second == 11:
            with pytest.raises(api.ProviderLimit):
                await api.serp("google_hotels", q="Goa")
        else:
            await api.serp("google_hotels", q="Goa")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_airports_and_geocoding(live):
    calls, respond = live
    assert await flights.airport("Goa, India") == "GOI,GOX"
    assert await flights.airport("LHR") == "LHR"
    respond(
        {
            "suggestions": [
                {"name": "Wrong", "id": "XYZ"},
                {"name": "Paris, France", "airports": [{"id": "CDG"}, {"id": "ORY"}]},
            ]
        }
    )
    assert await flights.airport("Paris, France") == "CDG,ORY"
    respond(
        {
            "results": [
                dict(name="Panjim", country="China"),
                dict(
                    name="Panjim",
                    country="India",
                    admin1="Goa",
                    latitude=15.5,
                    longitude=73.8,
                ),
            ]
        }
    )
    assert (await geo.geocode_destination("Goa, India"))["latitude"] == 15.5
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_mixed_weather(live, monkeypatch):
    today = datetime.now(timezone.utc).date()
    a, b = [today + timedelta(days=n) for n in (15, 16)]

    async def locate(city):
        return dict(
            name=city, country="India", timezone="UTC", latitude=15, longitude=73
        )

    async def response(url, **kwargs):
        forecast = "forecast" in url
        day = kwargs["start_date"]
        assert day == (a if forecast else weather.historical_day(b, today))
        return dict(
            daily=dict(
                time=[str(day)],
                temperature_2m_min=[20],
                temperature_2m_max=[29],
                precipitation_sum=[3],
                precipitation_probability_max=[10],
            )
        )

    monkeypatch.setattr(weather, "geocode_destination", locate)
    monkeypatch.setattr(weather, "fetch", response)
    result = await weather.get_weather("Goa", str(a), str(b))
    assert result["source"] == "mixed" and "Open-Meteo" in result["notes"]
    assert result["daily"][0]["rain_chance_pct"] == 10
    assert result["daily"][1]["rain_chance_pct"] is None
    assert "Climate estimate" in result["daily"][1]["basis"]
    assert weather.historical_day(date(2028, 2, 29), date(2027, 5, 1)) == date(
        2027, 2, 28
    )


def test_per_user_plan_limits(monkeypatch):
    with TestClient(main.app) as client:
        register(client)
        monkeypatch.setattr(
            main,
            "settings",
            main.settings.model_copy(
                update={"USE_MOCK_DATA": False, "LIVE_PLANS_PER_10_MIN": 1}
            ),
        )

        def request():
            return client.post("/api/plan", json={"query": "Plan a trip"})

        assert request().status_code == 200
        assert request().status_code == 429
        register(client)
        assert request().status_code == 200


@pytest.mark.asyncio
async def test_wrong_route_and_unpriced_results_excluded(live):
    calls, respond = live
    leg = {
        "airline": "Carrier",
        "flight_number": "AA 1",
        "departure_airport": {"id": "DEL", "time": "2035-01-19 08:00"},
        "arrival_airport": {"id": "PNQ", "time": "2035-01-19 11:00"},
    }
    respond(
        {
            "other_flights": [
                {"flights": [leg], "price": 100, "total_duration": 180},
                {"flights": [leg], "total_duration": 180},
            ]
        }
    )
    s = state()
    result = await domain("flight", TOOLS)(s)
    assert result["errors"] and not result["flights"]["options"]
    s.update(result)
    budget = await domain("budget", TOOLS)(s)
    assert budget["budget"]["partial"] and len(calls) == 1
    plan = await final_response({**s, **budget})
    assert "Partial estimate" in plan["final_response"]


@pytest.mark.asyncio
async def test_incomplete_forecast_keeps_available_days(live, monkeypatch):
    start = datetime.now(timezone.utc).date()
    end = start + timedelta(days=1)

    async def locate(city):
        return dict(
            name=city, country="India", timezone="UTC", latitude=15, longitude=73
        )

    async def response(url, **kwargs):
        return dict(
            daily=dict(
                time=[str(start), str(end)],
                temperature_2m_min=[20, None],
                temperature_2m_max=[29, None],
                precipitation_probability_max=[None, 10],
            )
        )

    monkeypatch.setattr(weather, "geocode_destination", locate)
    monkeypatch.setattr(weather, "fetch", response)
    data = await weather.get_weather("Goa", str(start), str(end))
    assert data["missing_dates"] == [str(end)]
    assert (
        len(data["daily"]) == 1
        and data["daily"][0]["condition"] == "Precipitation unknown"
    )


def fare(origin, destination, day):
    return dict(
        total_duration=100,
        price=5000,
        flights=[
            dict(
                airline="Test",
                flight_number="AA 22",
                departure_airport=dict(id=origin, time=day + " 08:00"),
                arrival_airport=dict(id=destination, time=day + " 09:40"),
            )
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "origin,destination,depart,arrive",
    [
        ("Dehradun", "Mumbai", "DED", "BOM"),
        ("Delhi", "Mumbai", "DEL", "BOM"),
        ("Mumbai", "Dehradun", "BOM", "DED"),
        ("Dehradoon", "Mubai", "DED", "BOM"),
        ("Dehra Dun", "Mumbai", "DED", "BOM"),
    ],
)
async def test_route_end_to_end(live, monkeypatch, origin, destination, depart, arrive):
    from app.graph import build_graph
    from app.nodes import supervisor
    from common.schemas import SupervisorPlan, TripConstraints
    from unittest.mock import AsyncMock

    calls, respond = live
    # Force an incorrect model answer to ensure the original words take precedence.
    model = SupervisorPlan(
        constraints=TripConstraints(
            origin="Delhi", destination="Mumbai", start_date="2035-01-19"
        ),
        selected_agents=["flight"],
        reasoning="Delhi flights",
    )
    monkeypatch.setattr(supervisor, "ask", AsyncMock(return_value=model))
    respond(
        {
            "best_flights": [
                fare("WRG", arrive, "2035-01-19"),
                fare(depart, arrive, "2035-01-19"),
            ]
        }
    )
    result = await build_graph(TOOLS).ainvoke(
        {"user_query": f"Find a flight from {origin} to {destination}."}
    )
    assert result["status"] == "completed" and len(calls) == 1
    assert calls[0]["engine"] == "google_flights"
    assert (calls[0]["departure_id"], calls[0]["arrival_id"]) == (depart, arrive)
    assert result["flights"]["options"][0]["route"] == f"{depart} → {arrive}"
    assert len(result["flights"]["options"]) == 1
    assert result["flights"]["searched_route"] in result["final_response"]
    if depart == "DED":
        assert result["constraints"]["origin"] == "Dehradun"
        assert "Delhi" not in result["final_response"]


@pytest.mark.asyncio
async def test_flight_cache_identity(live, monkeypatch):
    calls, respond = live

    async def request(self, url, params):
        calls.append(params)
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "best_flights": [
                    fare(
                        params["departure_id"],
                        params["arrival_id"],
                        params["outbound_date"],
                    )
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", request)
    base = dict(
        origin="Delhi",
        destination="Mumbai",
        depart_date="2035-01-19",
        return_date="2035-01-22",
        travelers=1,
    )
    for changes in (
        {},
        {"origin": "Dehradun"},
        {"destination": "Dehradun"},
        {"depart_date": "2035-01-20"},
        {"return_date": "2035-01-23"},
        {"travelers": 2},
        {"return_date": None},
        {},
    ):
        r = await flights.search_flights(**{**base, **changes})
        assert r["options"][0]["route"] == r["departure_id"] + " → " + r["arrival_id"]
    assert len(calls) == 7
    assert [c["departure_id"] for c in calls[:2]] == ["DEL", "DED"]
    assert r["departure_id"] == "DEL"


@pytest.mark.asyncio
async def test_nearby_airport_requires_confirmation(live):
    from app.graph import build_graph

    calls, respond = live
    g = build_graph(TOOLS)
    q = "Find a flight from Bhilai to Bengaluru."
    result = await g.ainvoke({"user_query": q})
    assert result["status"] == "clarify" and "Raipur" in result["final_response"]
    assert not calls and not result["constraints"]["origin"]
    respond({"best_flights": [fare("RPR", "BLR", result["constraints"]["start_date"])]})
    confirmed = await g.ainvoke({"user_query": q + " from Raipur"})
    assert (
        confirmed["status"] == "completed"
        and "RPR → BLR" in confirmed["final_response"]
    )


@pytest.mark.asyncio
async def test_unresolved_origin_never_uses_hub(live, monkeypatch):
    from app.graph import build_graph
    from app.nodes import supervisor

    calls, respond = live
    monkeypatch.setattr(supervisor, "settings", api.settings)
    respond(
        {
            "suggestions": [
                {
                    "name": "Unknownville, India",
                    "airports": [{"city": "Delhi", "id": "DEL"}],
                }
            ]
        }
    )
    result = await build_graph(TOOLS).ainvoke(
        {"user_query": "Find a flight from Unknownville to Mumbai."}
    )
    assert result["status"] == "clarify" and "airport" in result["final_response"]
    assert [c["engine"] for c in calls] == ["google_flights_autocomplete"]


@pytest.mark.asyncio
async def test_no_matching_flights(live):
    from app.graph import build_graph

    calls, respond = live
    respond({"other_flights": []})
    r = await build_graph(TOOLS).ainvoke(
        {"user_query": "Find a flight from Dehradun to Mumbai."}
    )
    assert r["status"] == "clarify" and "different dates" in r["final_response"]
    assert len(calls) == 1 and calls[0]["departure_id"] == "DED"


@pytest.mark.asyncio
async def test_model_may_not_default_departure(monkeypatch):
    from app.nodes import supervisor
    from common.schemas import SupervisorPlan, TripConstraints
    from unittest.mock import AsyncMock

    model = SupervisorPlan(
        constraints=TripConstraints(origin="Delhi", destination="Mumbai"),
        selected_agents=["flight"],
        reasoning="assumed",
    )
    monkeypatch.setattr(supervisor, "ask", AsyncMock(return_value=model))
    result = await supervisor.supervisor({"user_query": "Find a flight to Mumbai."})
    assert result["needs_clarification"] and result["constraints"]["origin"] is None


@pytest.mark.asyncio
async def test_weather_quota_origin(live, monkeypatch):
    from common.quota import Limit, ProviderCooldown

    calls, respond = live
    respond({}, 429)
    with pytest.raises(api.ExternalLimit):
        await api.fetch(
            "https://api.open-meteo.com/v1/forecast", latitude=19, longitude=72
        )
    for rejection, reason in [(Limit, "internal"), (ProviderCooldown, "external")]:

        async def meter(provider):
            assert provider == "weather"
            raise rejection()

        monkeypatch.setattr(api, "meter", meter)
        with pytest.raises(api.ProviderLimit) as exc:
            await api.fetch(
                "https://api.open-meteo.com/v1/forecast", latitude=19, longitude=72
            )
        assert exc.value.reason == reason
    assert len(calls) == 1
