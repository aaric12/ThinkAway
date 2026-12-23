import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from common.schemas import WeatherDay
from . import fetch, settings
from .geo import AmbiguousLocation, geocode_destination


def historical_day(day, today):
    year = min(today.year, day.year - 1)
    while True:
        try:
            prior = day.replace(year=year)
        except ValueError:
            prior = date(year, 2, 28)
        if prior <= today - timedelta(days=7):
            return prior
        year -= 1


async def get_weather(destination: str, start_date: str, end_date: str) -> dict:
    """Get daily Celsius forecast or historical estimates for inclusive ISO dates."""
    start, end = map(date.fromisoformat, (start_date, end_date))
    if not 0 <= (end - start).days < 366:
        raise ValueError("Invalid weather interval")
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    mock = settings.USE_MOCK_DATA
    try:
        geo = await geocode_destination(destination)
    except AmbiguousLocation:
        return {"error": "location_confirmation"}
    today = date.today() if mock else datetime.now(ZoneInfo(geo["timezone"])).date()
    groups = {}
    for day in dates:
        if day < today:
            source, actual = "historical", day
        elif day < today + timedelta(days=16):
            source, actual = "forecast", day
        else:
            source, actual = "climatology", historical_day(day, today)
        groups.setdefault(source, []).append((day, actual))

    async def load(source, pairs):
        forecast = source == "forecast"
        recent = source == "historical" and pairs[0][0] >= today - timedelta(days=90)
        endpoint = (
            "api.open-meteo.com/v1/forecast"
            if forecast or recent
            else "archive-api.open-meteo.com/v1/archive"
        )
        rain = "precipitation_probability_max" if forecast else "precipitation_sum"
        if not mock:
            actual_dates = [d for _, d in pairs]
            data = (
                await fetch(
                    "https://" + endpoint,
                    latitude=geo["latitude"],
                    longitude=geo["longitude"],
                    start_date=min(actual_dates),
                    end_date=max(actual_dates),
                    timezone="auto",
                    daily="temperature_2m_min,temperature_2m_max," + rain,
                )
            )["daily"]
            indices = {v: i for i, v in enumerate(data["time"])}
        rows = []
        for day, actual in pairs:
            if mock:
                low, high, chance = 22, 31, 70 if (day - start).days % 3 == 1 else 15
                wet = chance >= 50
                basis = "Simulated"
            else:
                i = indices.get(str(actual))
                if (
                    i is None
                    or data["temperature_2m_min"][i] is None
                    or data["temperature_2m_max"][i] is None
                ):
                    continue
                low, high = data["temperature_2m_min"][i], data["temperature_2m_max"][i]
                chance = data[rain][i] if forecast else None
                wet = (
                    None
                    if data[rain][i] is None
                    else (chance >= 50 if forecast else data[rain][i] > 0)
                )
                basis = {
                    "forecast": "Forecast",
                    "historical": "Historical",
                    "climatology": f"Climate estimate from {actual}",
                }[source]
            rows.append(
                WeatherDay(
                    date=str(day),
                    temp_min_c=low,
                    temp_max_c=high,
                    rain_chance_pct=chance,
                    condition=(
                        "Precipitation unknown"
                        if wet is None
                        else ("Rain" if wet else "Dry")
                    ),
                    basis=basis,
                ).model_dump()
            )
        return rows

    chunks = await asyncio.gather(
        *(load(k, v) for k, v in groups.items()), return_exceptions=True
    )
    # Retain good forecast dates if the separate archive service fails, or vice versa.
    good = {
        key: chunk
        for key, chunk in zip(groups, chunks)
        if isinstance(chunk, list) and chunk
    }
    if not good:
        if isinstance(chunks[0], Exception):
            raise chunks[0]
        raise ValueError("No weather data")
    source = next(iter(groups)) if len(groups) == 1 else "mixed"
    notes = (
        "Simulated weather"
        if mock
        else (
            f'{geo["name"]}, {geo["country"]} · Weather by Open-Meteo (https://open-meteo.com/), geocoding by GeoNames · CC BY 4.0 · '
            + " · ".join(
                f"{pairs[0][0]} to {pairs[-1][0]}: "
                + (
                    f"historical climate estimate using {pairs[0][1]} to {pairs[-1][1]}, not a forecast"
                    if key == "climatology"
                    else key
                )
                for key, pairs in groups.items()
                if key in good
            )
        )
    )
    if not mock and geo.get("proxy"):
        notes = (
            f"Weather proxy for {destination} using {geo['name']} ({geo.get('region') or geo['country']}). Local conditions may vary. "
            + notes
        )
    daily = [row for chunk in good.values() for row in chunk]
    present = {row["date"] for row in daily}
    missing = [str(day) for day in dates if str(day) not in present]
    if missing:
        notes += " · Weather unavailable for " + ", ".join(missing)
    return dict(source=source, daily=daily, notes=notes, missing_dates=missing)
