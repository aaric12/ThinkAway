import asyncio
import re
from datetime import date
from random import Random

from common.airports import NEARBY, canonical, local_code, plausible
from common.schemas import FlightOption

from . import price, retrieved, serp, settings


class UnresolvedAirport(ValueError):
    """No unambiguous identity. Never assume an alternative airport."""


async def airport(place):
    if not plausible(place):
        raise UnresolvedAirport()
    if code := local_code(place):
        return code
    place = canonical(place)
    city = place.split(",")[0].strip().casefold()
    if city in NEARBY:
        raise UnresolvedAirport()
    data = await serp("google_flights_autocomplete", q=place)
    matches = set()
    candidates = set()
    for item in data.get("suggestions", []):
        name = item.get("name", "").casefold()
        if not all(
            region.strip().casefold() in {v.strip() for v in name.split(",")[1:]}
            for region in place.split(",")[1:]
        ):
            continue
        if city not in {
            name.split(",")[0],
            item.get("city", "").casefold(),
            item.get("id", "").casefold(),
        }:
            continue
        # Only pass through an alternative explicitly linked by the provider to
        # this qualified place. Never assume proximity, access or drive time.
        for a in item.get("airports") or []:
            if (
                "," in place
                and item.get("id")
                and a.get("city_id") == item["id"]
                and a.get("city")
                and a["city"].casefold() != city
                and re.fullmatch("[A-Z]{3}", a.get("id", ""))
            ):
                candidates.add(a["id"])
        codes = [
            a["id"]
            for a in item.get("airports", []) or [item]
            if re.fullmatch("[A-Z]{3}", a.get("id", ""))
            and (
                not a.get("city")
                or a["city"].casefold() == city
                or a["id"].casefold() == city
            )
            and (
                not a.get("city_id")
                or not item.get("id")
                or a["city_id"] == item["id"]
                or a is item
            )
        ]
        if codes:
            matches.add(",".join(dict.fromkeys(codes)))
    if len(matches) == 1:
        return matches.pop()
    raise UnresolvedAirport(sorted(candidates) if not matches else [])


def flight(row, travelers):
    legs = row["flights"]
    total = row["price"]
    if not price(total) or not legs or not price(row["total_duration"]):
        raise ValueError("Incomplete fare")
    first, last = legs[0]["departure_airport"], legs[-1]["arrival_airport"]
    return FlightOption(
        airline=" / ".join(dict.fromkeys(leg["airline"] for leg in legs)),
        flight_no=" / ".join(leg["flight_number"] for leg in legs),
        route=first["id"] + " → " + last["id"],
        depart_time=first["time"],
        arrive_time=last["time"],
        duration=f'{row["total_duration"]} min',
        stops=len(legs) - 1,
        party_price_inr=total,
        price_per_person_inr=total / travelers,
    )


async def search_flights(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    travelers: int = 1,
    max_price: float | None = None,
) -> dict:
    """Find INR fares per person for ISO dates, including return when specified."""
    mock = settings.USE_MOCK_DATA
    options = []
    for field, place in (("origin", origin), ("arrival_airport", destination)):
        if not plausible(place) or (
            mock
            and not local_code(place)
            and re.search(
                r"\b(valley|village|island|national park|district)\b", place, re.I
            )
        ):
            return {"error": "airport_confirmation", "field": field}
    if mock:
        departure = local_code(origin) or canonical(origin)
        arrival = local_code(destination) or canonical(destination)
        rng = Random(origin + destination + depart_date)
        for i in range(3):
            options.append(
                FlightOption(
                    airline="Demo Air",
                    route=f"{departure} → {arrival}",
                    flight_no=f"DM{100+i}",
                    depart_time=f"{10+i}:00",
                    arrive_time=f"{12+i}:30",
                    duration="150 min",
                    stops=int(i == 0),
                    price_per_person_inr=(2500 + i * 900 + rng.randrange(500))
                    * (2 if return_date else 1),
                )
            )
    else:

        if (
            not 1 <= travelers <= 9
            or date.fromisoformat(depart_date) < date.today()
            or (
                return_date
                and date.fromisoformat(return_date) < date.fromisoformat(depart_date)
            )
        ):
            raise ValueError("Invalid flight search")
        departure, arrival = await asyncio.gather(
            airport(origin), airport(destination), return_exceptions=True
        )
        for field, resolved in (("origin", departure), ("arrival_airport", arrival)):
            if isinstance(resolved, UnresolvedAirport):
                return {
                    "error": "airport_confirmation",
                    "field": field,
                    "candidates": resolved.args[0] if resolved.args else [],
                }
            if isinstance(resolved, BaseException):
                raise resolved
        if departure == arrival:
            raise ValueError("Same airport")
        data = await serp(
            "google_flights",
            departure_id=departure,
            arrival_id=arrival,
            outbound_date=depart_date,
            adults=travelers,
            type=1 if return_date else 2,
            **({"return_date": return_date} if return_date else {}),
        )
        for row in (data.get("best_flights") or []) + (data.get("other_flights") or []):
            try:
                legs = row["flights"]
                first = legs[0]["departure_airport"]
                last = legs[-1]["arrival_airport"]
                if (
                    first["id"] not in departure.split(",")
                    or last["id"] not in arrival.split(",")
                    or first["time"][:10] != depart_date
                ):
                    continue
                options.append(flight(row, travelers))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                continue
        options.sort(key=lambda o: (o.stops > 1, o.price_per_person_inr))
    return dict(
        currency="INR",
        source="mock" if mock else "SerpAPI",
        departure_id=departure,
        arrival_id=arrival,
        retrieved_at=None if mock else retrieved(data),
        options=[
            o.model_dump()
            for o in options
            if max_price is None or o.price_per_person_inr <= max_price
        ][:3],
    )
