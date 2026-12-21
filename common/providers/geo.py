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
    parts = [part.strip().casefold() for part in destination.split(",")]
    aliases = {
        "usa": "united states",
        "uk": "united kingdom",
        "uae": "united arab emirates",
    }
    parts[-1] = aliases.get(parts[-1], parts[-1])
    india = len(parts) == 1 or parts[-1] in {"in", "india", "himachal pradesh"}
    query = (
        {"goa": "Panjim", "kerala": "Kochi", "bangalore": "Bengaluru"}.get(
            parts[0], city
        )
        if india
        else city
    )
    rows = (
        await fetch(
            "https://geocoding-api.open-meteo.com/v1/search", name=query, count=30
        )
    )["results"]

    def matches(row):
        if row["name"].casefold() != query.casefold():
            return False
        regions = {
            row.get(k, "").casefold()
            for k in ("country", "country_code", "admin1", "admin2")
        }
        if india and parts[0] in {"goa", "kerala", "manali"}:
            return (
                "india" in regions
                and ("himachal pradesh" if parts[0] == "manali" else parts[0])
                in regions
            )
        return all(x in regions for x in parts[1:])

    row = next((r for r in rows if matches(r)), None)
    if not row:
        raise ValueError("Unknown location")
    return dict(
        name=row["name"],
        country=row["country"],
        latitude=float(row["latitude"]),
        longitude=float(row["longitude"]),
        timezone=row.get("timezone", "UTC"),
    )
