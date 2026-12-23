import re
import unicodedata
from common.airports import plausible
from . import fetch, settings


class AmbiguousLocation(ValueError):
    pass


async def geocode_destination(destination: str) -> dict:
    """Resolve a place to coordinates and country."""
    city = destination.split(",")[0].strip()
    if not plausible(destination):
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

    def normalized(value):
        return "".join(
            c
            for c in unicodedata.normalize("NFKD", value or "").casefold()
            if c.isalnum()
        )

    required = parts[1:]
    if india and parts[0] in {"goa", "kerala", "manali"}:
        required = ["india", "himachal pradesh" if parts[0] == "manali" else parts[0]]
    # One additional query at most. A proxy requires explicit regional evidence.
    queries = [query]
    base = re.sub(
        r"^(?:village|town|valley) of | (?:valley|village|town)$", "", query, flags=re.I
    ).strip()
    if base != query and base and required:
        queries.append(base)
    for term in queries:
        data = await fetch(
            "https://geocoding-api.open-meteo.com/v1/search", name=term, count=30
        )
        matches = {}
        for row in data.get("results") or []:
            if normalized(row.get("name")) != normalized(term) or not row.get(
                "country"
            ):
                continue
            regions = {
                normalized(row.get(k))
                for k in (
                    "country",
                    "country_code",
                    "admin1",
                    "admin2",
                    "admin3",
                    "admin4",
                )
            }
            if not all(normalized(x) in regions for x in required):
                continue
            lat, lon = row.get("latitude"), row.get("longitude")
            if (
                type(lat) not in (int, float)
                or type(lon) not in (int, float)
                or not (-90 <= lat <= 90 and -180 <= lon <= 180)
            ):
                continue
            if (
                term != query
                and row.get("feature_code")
                and not row["feature_code"].startswith("PPL")
            ):
                continue
            matches[lat, lon] = dict(
                name=row["name"],
                country=row["country"],
                latitude=lat,
                longitude=lon,
                timezone=row.get("timezone") or "UTC",
                proxy=term != city,
                region=row.get("admin1"),
            )
        if len(matches) > 1:
            raise AmbiguousLocation(
                "Ambiguous location. Specify a district and country."
            )
        if matches:
            return next(iter(matches.values()))
    raise ValueError("Unknown location")
