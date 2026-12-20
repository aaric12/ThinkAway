from random import Random

from common.schemas import FlightOption

from . import serp, settings


async def search_flights(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    travelers: int = 1,
    max_price: float | None = None,
) -> dict:
    """Find INR fares per person for ISO dates, including return when specified."""
    mock = settings.USE_MOCK_DATA or not settings.SERPAPI_KEY
    options = []
    if mock:
        rng = Random(origin + destination + depart_date)
        for i in range(3):
            options.append(
                FlightOption(
                    airline="Demo Air",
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

        async def airport(city):
            result = await serp("google_flights_autocomplete", q=city)
            return result["suggestions"][0]["airports"][0]["id"]

        data = await serp(
            "google_flights",
            departure_id=await airport(origin),
            arrival_id=await airport(destination),
            outbound_date=depart_date,
            adults=travelers,
            type=1 if return_date else 2,
            **({"return_date": return_date} if return_date else {}),
        )
        for row in (data.get("best_flights", []) + data.get("other_flights", []))[:3]:
            legs = row["flights"]
            options.append(
                FlightOption(
                    airline=legs[0]["airline"],
                    flight_no=legs[0]["flight_number"],
                    depart_time=legs[0]["departure_airport"]["time"],
                    arrive_time=legs[-1]["arrival_airport"]["time"],
                    duration=f'{row["total_duration"]} min',
                    stops=len(legs) - 1,
                    price_per_person_inr=row["price"] / travelers,
                )
            )
    return dict(
        currency="INR",
        source="mock" if mock else "SerpAPI",
        options=[
            o.model_dump()
            for o in options
            if max_price is None or o.price_per_person_inr <= max_price
        ],
    )
