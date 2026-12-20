from datetime import date, timedelta

from common.schemas import WeatherDay

from . import fetch, settings
from .geo import geocode_destination


async def get_weather(destination: str, start_date: str, end_date: str) -> dict:
    """Get daily Celsius forecast or prior-year climate for inclusive ISO dates."""
    start, end = map(date.fromisoformat, (start_date, end_date))
    if not 0 <= (end - start).days < 366:
        raise ValueError("Invalid weather interval")
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    archive = end >= date.today() + timedelta(days=16)
    source = "climatology" if archive else "forecast"

    def historic(d):
        return d.replace(
            year=d.year - 1, day=28 if d.month == 2 and d.day == 29 else d.day
        )

    if not settings.USE_MOCK_DATA:
        geo = await geocode_destination(destination)
        endpoint = (
            "archive-api.open-meteo.com/v1/archive"
            if archive
            else "api.open-meteo.com/v1/forecast"
        )
        rain = "precipitation_sum" if archive else "precipitation_probability_max"
        data = (
            await fetch(
                "https://" + endpoint,
                latitude=geo["latitude"],
                longitude=geo["longitude"],
                start_date=historic(start) if archive else start,
                end_date=historic(end) if archive else end,
                timezone="auto",
                daily="temperature_2m_min,temperature_2m_max," + rain,
            )
        )["daily"]
    days = []
    for i, d in enumerate(dates):
        low, high, chance = 22, 31, 70 if i % 3 == 1 else 15
        wet = chance >= 50
        if not settings.USE_MOCK_DATA:
            j = data["time"].index(str(historic(d) if archive else d))
            low, high = data["temperature_2m_min"][j], data["temperature_2m_max"][j]
            chance = None if archive else data[rain][j]
            wet = data[rain][j] > 0 if archive else chance >= 50
        days.append(
            WeatherDay(
                date=str(d),
                temp_min_c=low,
                temp_max_c=high,
                rain_chance_pct=chance,
                condition="Rain" if wet else "Dry",
            ).model_dump()
        )
    return dict(
        source=source,
        daily=days,
        notes=("Mock " if settings.USE_MOCK_DATA else "")
        + ("previous-year climatology" if archive else "forecast"),
    )
