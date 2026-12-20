from datetime import date
from random import Random

from common.schemas import HotelOption

from . import serp, settings


async def search_hotels(
    destination: str,
    check_in: str,
    check_out: str,
    travelers: int = 1,
    max_price_per_night: float | None = None,
) -> dict:
    """Find rooms for ISO dates with INR nightly prices."""
    nights = max(0, (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days)
    mock = settings.USE_MOCK_DATA or not settings.SERPAPI_KEY
    if mock:
        rng = Random(destination + check_in)
        options = [
            HotelOption(
                name=f"Demo Lodge {i+1}",
                area="City centre",
                rating=3 + i * 0.5,
                price_per_night_inr=950 + 1100 * i + rng.randrange(300),
            )
            for i in range(4)
        ]
    else:
        data = await serp(
            "google_hotels",
            q=destination + " hotels",
            check_in_date=check_in,
            check_out_date=check_out,
            adults=travelers,
        )
        options = [
            HotelOption(
                name=r["name"],
                area=destination,
                rating=r["overall_rating"],
                price_per_night_inr=r["rate_per_night"]["extracted_lowest"],
            )
            for r in data["properties"]
            if "overall_rating" in r
            and "extracted_lowest" in r.get("rate_per_night", {})
        ][:4]
    return dict(
        currency="INR",
        source="mock" if mock else "SerpAPI",
        nights=nights,
        options=[
            o.model_dump()
            for o in options
            if max_price_per_night is None
            or o.price_per_night_inr <= max_price_per_night
        ],
    )
