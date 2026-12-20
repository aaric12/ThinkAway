from . import fetch, settings


async def geocode_destination(destination: str) -> dict:
    """Resolve a place to coordinates and country."""
    city = destination.split(",")[0].strip()
    if not city:
        raise ValueError("Missing city")
    if settings.USE_MOCK_DATA:
        lat, lon = {"goa": (15.49, 73.82), "delhi": (28.61, 77.21)}.get(
            city.lower(), (0, 0)
        )
        return dict(name=city, country="Mock", latitude=lat, longitude=lon)
    row = (
        await fetch(
            "https://geocoding-api.open-meteo.com/v1/search", name=city, count=1
        )
    )["results"][0]
    return dict(
        name=row["name"],
        country=row["country"],
        latitude=float(row["latitude"]),
        longitude=float(row["longitude"]),
    )
