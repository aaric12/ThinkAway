import asyncio
import json
import logging
import re
import time
from datetime import date
from statistics import median

from app import prompts
from common.config import settings
from common.llm import ask
from common.schemas import BudgetResult, FlightResult, HotelResult, WeatherResult

NAMES = {
    "flight": "search_flights",
    "hotel": "search_hotels",
    "weather": "get_weather",
    "budget": "get_local_costs",
}


def calculate(s, rates):
    c = s["constraints"]
    n = c["num_days"]
    p = n * c["travelers"]
    b = c.get("budget_inr")
    items = {k: s.get(k, {}).get("total_price_inr", 0) for k in ("flights", "hotels")}
    items["hotel"] = items.pop("hotels")
    items.update(
        food=rates.get("food_per_person_per_day", 0) * p,
        local_transport=rates.get("transport_per_day", 0) * n,
        activities=rates.get("activities_per_person_per_day", 0) * p,
    )
    if any(type(v) not in (int, float) or not 0 <= v < 1e12 for v in items.values()):
        raise ValueError("Invalid cost")
    items["buffer"] = round(sum(items.values()) * 0.1)
    total = sum(items.values())
    return BudgetResult(
        breakdown=items,
        total_inr=total,
        budget_inr=b,
        within_budget=total <= b if b else None,
        difference_inr=b - total if b else None,
        suggestions=[
            k + " not included" for k, v in items.items() if not v and k != "buffer"
        ],
    )


def is_one_way(s):
    return bool(re.search(r"\bone[ -]way\b", s.get("user_query", ""), re.I))


def domain(name, tools):
    tool = next((t for t in tools if t.name == NAMES[name]), None)

    async def node(s):
        start = time.monotonic()
        c = s["constraints"]
        n = c["num_days"]
        a, b = c["start_date"], c["end_date"]
        people = c["travelers"]
        one_way = is_one_way(s)
        args = dict(
            destination=c["destination"],
            **{
                "flight": dict(
                    origin=c.get("origin"),
                    depart_date=a,
                    **({} if one_way else {"return_date": b}),
                    travelers=people,
                ),
                "hotel": dict(check_in=a, check_out=b, travelers=people),
                "weather": dict(start_date=a, end_date=b),
                "budget": dict(days=n, style=c.get("style") or "mid", travelers=people),
            }[name],
        )
        key = {"flight": "flights", "hotel": "hotels"}.get(name, name)
        errors = []
        if tool and name != "budget" and all(v is not None for v in args.values()):
            choice = await ask(
                getattr(prompts, name.upper()),
                {"constraints": c, "tool_arguments": args},
                tool=tool,
            )
            if choice and choice != tool.name:
                raise ValueError("Unexpected tool")
        try:
            if None in args.values():
                raise ValueError()
            data = await asyncio.wait_for(
                tool.ainvoke(
                    args,
                    config={
                        "recursion_limit": 6,
                        "metadata": {
                            "agent": name,
                            "selected_agents": s.get("selected_agents", []),
                        },
                    },
                ),
                settings.TOOL_TIMEOUT_SECONDS,
            )
            if isinstance(data, list):
                data = data[0]["text"]
            if isinstance(data, str):
                data = json.loads(data)
            if "error" in data or (name != "weather" and data.get("currency") != "INR"):
                raise ValueError()
            if name == "flight":
                result = FlightResult(
                    options=data["options"], total_price_inr=0, notes=data["source"]
                )
                if any(
                    not 0 < o.price_per_person_inr < 1e9 or o.stops < 0
                    for o in result.options
                ):
                    raise ValueError()
                result.recommended_index = min(
                    range(len(result.options)),
                    key=lambda i: (
                        result.options[i].stops > 1,
                        result.options[i].price_per_person_inr,
                    ),
                )
                result.total_price_inr = (
                    result.options[result.recommended_index].price_per_person_inr
                    * people
                )
            elif name == "hotel":
                result = HotelResult(
                    options=data["options"],
                    nights=n - 1,
                    total_price_inr=0,
                    notes=data["source"],
                )
                prices = [o.price_per_night_inr for o in result.options]
                if any(not 0 < v < 1e9 for v in prices) or any(
                    not 0 <= o.rating <= 5 for o in result.options
                ):
                    raise ValueError()
                limit = (
                    c["budget_inr"] * 0.35 / max(n - 1, 1)
                    if c.get("budget_inr")
                    else median(prices) * 1.25
                )
                eligible = [
                    i
                    for i, v in enumerate(prices)
                    if v <= limit
                    and (c.get("budget_inr") or v >= median(prices) * 0.75)
                ]
                result.recommended_index = (
                    max(eligible, key=lambda i: result.options[i].rating)
                    if eligible
                    else prices.index(min(prices))
                )
                result.total_price_inr = prices[result.recommended_index] * (n - 1)
            elif name == "weather":
                days = data["daily"]
                if len(days) != n or any(
                    not (-100 <= day["temp_min_c"] <= day["temp_max_c"] <= 70)
                    or (
                        day.get("rain_chance_pct") is not None
                        and not 0 <= day["rain_chance_pct"] <= 100
                    )
                    for day in days
                ):
                    raise ValueError()
                result = WeatherResult(
                    source=data["source"],
                    daily=days,
                    summary=f'{data.get("notes",data["source"])}. {min(d["temp_min_c"] for d in days)}–{max(d["temp_max_c"] for d in days)} °C.',
                    packing_tips=[
                        "Rain shell",
                        "Walking shoes",
                        "Water bottle",
                        "Light layers",
                    ],
                )
            else:
                if any(
                    type(data[k]) not in (int, float)
                    for k in (
                        "food_per_person_per_day",
                        "transport_per_day",
                        "activities_per_person_per_day",
                    )
                ):
                    raise ValueError()
                result = calculate(
                    s,
                    {
                        k: data[k]
                        for k in (
                            "food_per_person_per_day",
                            "transport_per_day",
                            "activities_per_person_per_day",
                        )
                    },
                )
        except Exception:
            msg = name + " data unavailable"
            errors.append(msg)
            if name == "budget":
                result = calculate(s, {})
            elif name == "weather":
                result = WeatherResult(
                    source="forecast", daily=[], summary=msg, packing_tips=[]
                )
            else:
                result = (FlightResult if name == "flight" else HotelResult)(
                    options=[], notes=msg, total_price_inr=0, nights=n - 1
                )
        if name == "budget" and result.within_budget is False:
            tips = await ask(
                prompts.SAVE.format(
                    total=result.total_inr,
                    budget=result.budget_inr,
                    breakdown=result.breakdown,
                ),
                c,
            )
            amounts = {float(v) for v in result.breakdown.values() if v}
            suggestions = []
            for line in (tips or "").splitlines():
                numbers = {
                    float(v)
                    for v in re.findall(r"\d+(?:\.\d+)?", line.replace(",", ""))
                }
                if numbers and numbers <= amounts:
                    suggestions.append(line)
            if not suggestions:
                for category, action in (
                    ("activities", "Skip paid activities"),
                    (
                        "local_transport",
                        "Walk where safe instead of paid local transport",
                    ),
                ):
                    if saving := result.breakdown[category]:
                        suggestions.append(f"{action} to save up to INR {saving:,.0f}.")
            result.suggestions.extend(suggestions[:4])
        line = f"{name}: {time.monotonic()-start:.2f}s"
        logging.info(line)
        return {key: result.model_dump(), "errors": errors, "trace": [line]}

    return node


async def itinerary(s):
    c = s["constraints"]
    n = c["num_days"]
    hotel = s.get("hotels", {})
    area = (
        hotel["options"][hotel["recommended_index"]]["area"]
        if hotel.get("options")
        else "central district"
    )
    w = s.get("weather", {})
    costs = s.get("budget", {}).get("breakdown", {})
    feedback = s.get("feedback", "")
    previous = s.get("itinerary", "")
    prompt = prompts.PLAN.format(
        **c,
        days=n,
        hotel_area=area,
        weather_summary=w.get("summary"),
        activity_budget=costs.get("activities", 0) / n,
        revision_block=(
            prompts.CHANGE.format(feedback=feedback, previous_draft=previous)
            if previous
            else ""
        ),
    )
    draft = await ask(
        prompt, dict(today=date.today(), weather=w, costs=costs), temperature=0.4
    )
    if not draft:
        lines = [f'{n} days in {c["destination"]} · {c["start_date"]}']
        old = previous.split("\n\n## Day ")
        target = re.search(r"day (\d+)", feedback.lower())
        for i in range(n):
            if previous and target and int(target[1]) != i + 1:
                lines.append("## Day " + old[i + 1].split("\n\nChanges made")[0])
                continue
            rain = bool(w.get("daily") and w["daily"][i]["condition"] == "Rain")
            theme = (
                "Indoor galleries"
                if rain
                else (
                    "Beach walk"
                    if "beach" in feedback.lower() or "beaches" in c["interests"]
                    else "Neighbourhood walk"
                )
            )
            if not rain:
                if (
                    "beach" in feedback.lower()
                    and "fewer beaches" not in feedback.lower()
                ):
                    theme = "Coastal walk and beach picnic"
                elif "food" in c["interests"] and i % 2:
                    theme = "Local food trail"
                elif "history" in c["interests"]:
                    theme = "Heritage walk"
                elif "nature" in c["interests"]:
                    theme = "Garden walk"
            spend = (
                str(
                    round(
                        sum(
                            costs.get(k, 0)
                            for k in ("food", "activities", "local_transport")
                        )
                        / n
                    )
                )
                + " INR"
                if costs
                else "check locally"
            )
            lines.append(
                f"## Day {i+1} - {theme}\n- Morning · {theme} near {area} (check locally)\n- Afternoon · {'Covered market' if rain else 'Explore the local market'} and try a regional thali\n- Evening · Café near your stay, return by local transport\n- Estimated local spend · {spend}"
                + (f"\n- Preference · {feedback}" if feedback else "")
            )
        if previous:
            lines.append("Changes made · " + feedback)
        draft = "\n\n".join(lines)
    return {"itinerary": draft, "status": "awaiting_approval"}


async def final_response(s):
    c = s["constraints"]
    lines = [
        f'# {c["destination"]} · {c["start_date"]} to {c["end_date"]}',
        *c["assumptions"],
    ]
    if c.get("notes"):
        lines.append(c["notes"])
    lines.append(
        f'{c["travelers"]} traveler(s) · {c["num_days"]} days'
        + (f' · From {c["origin"]}' if c.get("origin") else "")
    )
    for key in ("flights", "hotels"):
        r = s.get(key)
        if not r or not r["options"]:
            continue
        lines.append("## " + key.title() + " · " + r["notes"])
        if key == "flights":
            lines.append("One-way fares" if is_one_way(s) else "Round-trip fares")
        for i, o in enumerate(r["options"]):
            lines.append(
                ("* **Recommended** " if i == r["recommended_index"] else "* ")
                + (
                    f'{o["airline"]} {o["flight_no"]} · {o["depart_time"]}–{o["arrive_time"]}, {o["stops"]} stops · INR {o["price_per_person_inr"]} per person'
                    if key == "flights"
                    else f'{o["name"]}, {o["area"]} · {o["rating"]}/5 · INR {o["price_per_night_inr"]} per night'
                )
            )
    if w := s.get("weather"):
        lines.extend(
            ["## Weather and packing", w["summary"], ", ".join(w["packing_tips"])]
        )
    if b := s.get("budget"):
        lines.extend(
            [
                "## Budget",
                "|Item|INR|\n|---|---:|\n"
                + "\n".join(f"|{k}|{v:,.0f}|" for k, v in b["breakdown"].items())
                + f'\n|**Total**|{b["total_inr"]:,.0f}|',
            ]
        )
        if b["budget_inr"]:
            lines.append(
                f'{abs(b["difference_inr"])} INR '
                + ("under" if b["within_budget"] else "over")
                + " budget"
            )
        lines.extend(b["suggestions"])
    if s.get("itinerary"):
        lines.extend(["## Itinerary", s["itinerary"]])
    lines.append(
        "## Practical tips\nConfirm availability and prices before travelling."
    )

    # Preserve the approved draft and computed prices verbatim.
    tip = await ask(
        prompts.FINAL,
        {"destination": c["destination"], "interests": c["interests"]},
        temperature=0.4,
    )
    if tip:
        lines.append(tip)
    if s.get("errors"):
        lines.extend(["## Notes", *s["errors"]])
    return {"status": "completed", "final_response": "\n\n".join(lines)}
