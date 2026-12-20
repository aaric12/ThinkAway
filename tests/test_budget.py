from app.nodes.agents import calculate


def test_math():
    for limit in [5000, 20000]:
        s = dict(
            constraints=dict(num_days=2, travelers=2, budget_inr=limit),
            flights=dict(total_price_inr=6000),
        )
        b = calculate(
            s,
            dict(
                food_per_person_per_day=600,
                transport_per_day=300,
                activities_per_person_per_day=500,
            ),
        )
        assert b.total_inr == 12100 and b.breakdown["buffer"] == 1100
        assert (
            b.within_budget == (limit >= 12100)
            and "hotel not included" in b.suggestions
        )
