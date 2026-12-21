from datetime import date
from random import Random

from common.schemas import HotelOption

from . import price, retrieved, serp, settings


def hotel(row, nights, destination):
    # Choose exactly one quote. Prefer tax-inclusive rates over unspecified rates.
    for key, note in (
        ("extracted_after_taxes_fees", "Includes taxes and fees"),
        ("extracted_lowest", "Tax and fee inclusion unconfirmed"),
        ("extracted_display_price", "Tax and fee inclusion unconfirmed"),
        ("extracted_before_taxes_fees", "Excludes taxes and fees"),
    ):
        total = (row.get("total_rate") or {}).get(key)
        nightly = (row.get("rate_per_night") or {}).get(key)
        if price(total):
            break
        if price(nightly):
            total = nightly * nights
            note += " · stay estimated from nightly rate"
            break
    else:
        raise ValueError("No rate")
    area = row.get("address") or row.get("neighborhood")
    gps = row.get("gps_coordinates") or {}
    if not area and "latitude" in gps and "longitude" in gps:
        area = f'{destination} · {gps["latitude"]:.4f}, {gps["longitude"]:.4f}'
    rating = row["overall_rating"]
    if not row["name"].strip() or not 0 <= rating <= 5:
        raise ValueError("Invalid rating")
    return HotelOption(
        name=row["name"],
        area=area or destination,
        rating=rating,
        price_per_night_inr=total / nights,
        stay_price_inr=total,
        rate_note=note,
    )


async def search_hotels(
    destination: str,
    check_in: str,
    check_out: str,
    travelers: int = 1,
    max_price_per_night: float | None = None,
) -> dict:
    """Find rooms for ISO dates with INR nightly prices."""
    nights = max(0, (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days)
    mock = settings.USE_MOCK_DATA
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
        if nights < 1 or travelers < 1 or date.fromisoformat(check_in) < date.today():
            raise ValueError("Invalid hotel search")
        data = await serp(
            "google_hotels",
            q=destination + " hotels",
            check_in_date=check_in,
            check_out_date=check_out,
            adults=travelers,
        )
        options = []
        for row in data.get("properties", []):
            try:
                options.append(hotel(row, nights, destination))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    return dict(
        currency="INR",
        source="mock" if mock else "SerpAPI",
        retrieved_at=None if mock else retrieved(data),
        nights=nights,
        options=[
            o.model_dump()
            for o in options
            if max_price_per_night is None
            or o.price_per_night_inr <= max_price_per_night
        ],
    )
