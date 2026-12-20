TABLE = {
    "budget": (600, 300, 500),
    "mid": (1200, 600, 1200),
    "luxury": (2500, 1500, 3000),
}


async def get_local_costs(
    destination: str, days: int, travelers: int = 1, style: str = "mid"
) -> dict:
    """Estimate daily INR food, local transport and activity rates."""
    food, transport, activities = TABLE[style]
    return dict(
        food_per_person_per_day=food,
        transport_per_day=transport,
        activities_per_person_per_day=activities,
        currency="INR",
    )
