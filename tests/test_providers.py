import httpx
import pytest

from common.providers import costs, fetch, flights, geo, hotels, weather
from common.schemas import FlightOption, HotelOption, WeatherDay


@pytest.mark.asyncio
async def test_pipeline():
    a, b = "2030-01-01", "2030-01-03"
    assert (await geo.geocode_destination("Goa"))["latitude"] > 0
    f = await flights.search_flights("Delhi", "Goa", a, b)
    assert f == await flights.search_flights("Delhi", "Goa", a, b)
    assert len([FlightOption(**o) for o in f["options"]]) == 3
    h = await hotels.search_hotels("Goa", a, b)
    assert h["nights"] == 2 and len([HotelOption(**o) for o in h["options"]]) == 4
    w = await weather.get_weather("Goa", a, b)
    assert (
        w["source"] == "climatology" and len([WeatherDay(**o) for o in w["daily"]]) == 3
    )
    assert (await costs.get_local_costs("Goa", 3))["transport_per_day"] == 600


@pytest.mark.asyncio
@pytest.mark.parametrize("code,count", [(429, 3), (500, 3), (400, 1), (0, 3)])
async def test_retry(monkeypatch, code, count):
    calls = []

    async def fail(self, url, **kwargs):
        calls.append(url)
        if not code:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(code, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", fail)
    with pytest.raises(httpx.HTTPError):
        await fetch("https://example.org")
    assert len(calls) == count
