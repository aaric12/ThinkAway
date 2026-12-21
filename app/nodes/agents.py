import asyncio
import json
import logging
import re
import time
from datetime import date, timedelta
from statistics import median

from app import prompts
from common.airports import local_code
from common.config import settings
from common.llm import ask
from common.observability import span
from common.schemas import BudgetResult, FlightResult, HotelResult, WeatherResult

from .supervisor import requested_services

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
    partial = not rates or any(
        key in s and s[key].get("options") == [] for key in ("flights", "hotels")
    )
    return BudgetResult(
        breakdown=items,
        partial=partial,
        total_inr=total,
        budget_inr=b,
        within_budget=total <= b if b and not partial else None,
        difference_inr=b - total if b and not partial else None,
        suggestions=[
            k + " not included" for k, v in items.items() if not v and k != "buffer"
        ],
    )


def is_one_way(s):
    return (
        s.get("selected_agents") == ["flight"]
        and not s.get("constraints", {}).get("end_date")
    ) or bool(re.search(r"\bone[ -]way\b", s.get("user_query", ""), re.I))


def domain(name, tools):
    tool = next((t for t in tools if t.name == NAMES[name]), None)

    async def node(s):
        start = time.monotonic()
        c = s["constraints"]
        n = c["num_days"] or 1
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
        outcome = "Failed"
        unavailable = name + " data unavailable"
        if tool and name != "budget" and all(v is not None for v in args.values()):
            choice = await ask(
                getattr(prompts, name.upper()),
                {"tool_arguments": args},
                tool=tool,
            )
            if choice and choice != tool.name:
                raise ValueError("Unexpected tool")
        try:
            if None in args.values():
                raise ValueError()
            with span("mcp." + NAMES[name], "tool"):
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
            if isinstance(data, dict) and (
                data.get("error") == "provider_limit"
                or data.get("daily" if name == "weather" else "options") == []
            ):
                outcome = "Unavailable"
            if data.get("error") == "provider_limit":
                unavailable += (
                    " · provider request limit reached. Please try again later."
                )
            if "error" in data or (name != "weather" and data.get("currency") != "INR"):
                raise ValueError()
            if name in ("flight", "hotel"):
                stamp = data.get("retrieved_at")
                if data["source"] == "mock":
                    if not settings.USE_MOCK_DATA:
                        raise ValueError("Unexpected simulated quote")
                    label = "Simulated " + name + " prices"
                elif data["source"] == "SerpAPI":
                    label = "Live search · SerpApi Google " + (
                        "Flights" if name == "flight" else "Hotels"
                    )
                    if stamp:
                        label += f" · Retrieved {stamp}"
                else:
                    raise ValueError()
            if name == "flight":
                departure, arrival = data.get("departure_id"), data.get("arrival_id")
                for requested, resolved in (
                    (args["origin"], departure),
                    (args["destination"], arrival),
                ):
                    if not resolved or (
                        local_code(requested) and local_code(requested) != resolved
                    ):
                        raise ValueError("Flight search differs from requested route")

                def endpoint(place, code):
                    return (
                        code
                        if place.casefold() == code.casefold()
                        else f"{place} ({code})"
                    )

                route = f'{endpoint(args["origin"],departure)} → {endpoint(args["destination"],arrival)}'
                routes = (
                    {f"{departure} → {arrival}"}
                    if data["source"] == "mock"
                    else {
                        f"{src} → {dst}"
                        for src in departure.split(",")
                        for dst in arrival.split(",")
                    }
                )
                result = FlightResult(
                    searched_route=route,
                    options=data["options"],
                    total_price_inr=0,
                    notes=label,
                    retrieved_at=stamp,
                )
                if any(
                    not 0 < o.price_per_person_inr < 1e9
                    or o.stops < 0
                    or o.route not in routes
                    for o in result.options
                ):
                    raise ValueError()
                if not result.options:
                    unavailable = f"flight data unavailable for {route}. Try different dates or explicitly choose another airport."
                    raise ValueError("No matching flight")
                result.recommended_index = min(
                    range(len(result.options)),
                    key=lambda i: (
                        result.options[i].stops > 1,
                        result.options[i].price_per_person_inr,
                    ),
                )
                chosen = result.options[result.recommended_index]
                result.total_price_inr = (
                    chosen.party_price_inr
                    if chosen.party_price_inr is not None
                    else chosen.price_per_person_inr * people
                )
                if not 0 < result.total_price_inr < 1e9:
                    raise ValueError()
            elif name == "hotel":
                result = HotelResult(
                    options=data["options"],
                    nights=n - 1,
                    total_price_inr=0,
                    notes=label,
                    retrieved_at=stamp,
                )
                if data.get("nights", n - 1) != n - 1:
                    raise ValueError()
                prices = [
                    (
                        o.stay_price_inr
                        if o.stay_price_inr is not None
                        else o.price_per_night_inr * (n - 1)
                    )
                    for o in result.options
                ]
                if any(not 0 <= v < 1e9 or (n > 1 and not v) for v in prices) or any(
                    not 0 <= o.rating <= 5 or not 0 < o.price_per_night_inr < 1e9
                    for o in result.options
                ):
                    raise ValueError()
                style = c.get("style")
                limit = (
                    c["budget_inr"] * 0.35
                    if c.get("budget_inr")
                    else (max(prices) if style == "luxury" else median(prices) * 1.25)
                )

                def rank(i):
                    rating = result.options[i].rating
                    if prices[i] > limit or style == "budget":
                        return (prices[i] > limit, prices[i], -rating)
                    return (False, -rating, prices[i])

                order = sorted(range(len(prices)), key=rank)
                result.total_price_inr = prices[order[0]]
                if data["source"] == "mock":
                    result.recommended_index = order[0]
                else:
                    result.options = [result.options[i] for i in order[:4]]
            elif name == "weather":
                days = data["daily"]
                expected = {
                    str(date.fromisoformat(a) + timedelta(days=i)) for i in range(n)
                }
                missing = data.get("missing_dates", [])
                if (
                    not days
                    or len(days) + len(missing) != n
                    or ({day["date"] for day in days} | set(missing)) != expected
                    or any(
                        not (-100 <= day["temp_min_c"] <= day["temp_max_c"] <= 70)
                        or (
                            day.get("rain_chance_pct") is not None
                            and not 0 <= day["rain_chance_pct"] <= 100
                        )
                        for day in days
                    )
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
            msg = unavailable
            if name == "flight" and unavailable == "flight data unavailable":
                msg += f' for {args["origin"]} → {args["destination"]}. Please confirm the airport codes or choose different dates.'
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
                {"style": c["style"]},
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
            if tips and not suggestions:
                errors.append(
                    "Model savings advice could not be verified. Showing calculated alternatives."
                )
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
        payload = result.model_dump()
        if errors and any(e.startswith(name + " data") for e in errors):
            payload["outcome"] = outcome
        return {key: payload, "errors": errors, "trace": [line]}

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
    prompt = prompts.PLAN.format(revision_block=prompts.CHANGE if previous else "")
    payload = {
        key: c.get(key)
        for key in (
            "destination",
            "travelers",
            "start_date",
            "num_days",
            "interests",
            "style",
        )
    }
    payload.update(
        today=date.today(),
        hotel_area=area,
        weather=w.get("daily", [])[:n],
        weather_summary=w.get("summary"),
        costs=costs,
        activity_budget=costs.get("activities", 0) / n,
    )
    if previous:
        payload.update(previous_draft=previous, feedback=feedback)
    draft = await ask(
        prompt,
        payload,
        temperature=0.4,
        max_tokens=min(16000, 1024 + 400 * n),
    )
    if not draft:
        lines = [f'{n} days in {c["destination"]} · {c["start_date"]}']
        old = previous.split("\n\n## Day ")
        target = re.search(r"day (\d+)", feedback.lower())
        for i in range(n):
            if previous and target and int(target[1]) != i + 1:
                lines.append("## Day " + old[i + 1].split("\n\nChanges made")[0])
                continue
            current = str(date.fromisoformat(c["start_date"]) + timedelta(days=i))
            rain = any(
                d["date"] == current and d["condition"] == "Rain"
                for d in w.get("daily", [])
            )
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


def agent_status(s, name):
    key = {"flight": "flights", "hotel": "hotels"}.get(name, name)
    result = s.get(key)
    if not result:
        return "Failed"
    if name == "itinerary":
        return "Complete" if isinstance(result, str) and result.strip() else "Failed"
    if not isinstance(result, dict):
        return "Failed"
    if result.get("outcome") in ("Unavailable", "Failed"):
        return result["outcome"]
    field = {
        "flight": "options",
        "hotel": "options",
        "weather": "daily",
        "budget": "breakdown",
    }[name]
    if field not in result:
        return "Failed"
    if not result[field]:
        return "Unavailable"
    schema = {
        "flight": FlightResult,
        "hotel": HotelResult,
        "weather": WeatherResult,
        "budget": BudgetResult,
    }[name]
    try:
        schema.model_validate(result)
    except ValueError:
        return "Failed"
    if name in ("flight", "hotel") and not 0 <= result.get(
        "recommended_index", 0
    ) < len(result[field]):
        return "Failed"
    return "Complete"


def completion_issue(s, selected):
    """Apply the same success criteria to new results and restored checkpoints."""
    if not selected:
        return "Which travel service would you like me to search?"
    required = set(requested_services(s.get("user_query", "")))
    if not required.issubset(selected):
        return "The requested search did not run. Please retry your request."
    if len(selected) == 1:
        required.update(selected)
    if "itinerary" in selected:
        required.add("itinerary")
    elif "budget" in selected:
        required.add("budget")
    missing = [key for key in selected if agent_status(s, key) != "Complete"]
    if len(missing) == len(selected) or required.intersection(missing):
        key = next((key for key in missing if key in required), missing[0])
        detail = next(
            (msg for msg in s.get("errors", []) if msg.startswith(key + " data")),
            f"No usable {key} results were returned.",
        )
        return detail + " Please retry or enter a revised request."
    return None


async def final_response(s):
    c = s.get("constraints", {})
    selected = s.get("selected_agents")
    if selected is None:
        selected = [
            name
            for name, key in (
                ("flight", "flights"),
                ("hotel", "hotels"),
                ("weather", "weather"),
                ("budget", "budget"),
                ("itinerary", "itinerary"),
            )
            if s.get(key)
        ]
    issue = completion_issue(s, selected)
    if issue:
        return {"status": "clarify", "final_response": issue}
    flight_only = selected == ["flight"]
    if flight_only:
        dates = c["start_date"] + (f' to {c["end_date"]}' if c.get("end_date") else "")
        lines = [
            f'# Flights to {c["destination"]}',
            f'{dates} · {c["travelers"]} traveler(s)',
            *c["assumptions"],
        ]
    else:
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
    if c.get("starting_city"):
        lines.append(
            f'Starting city · {c["starting_city"]}. Ground transfer to {c["origin"]} is not included.'
        )
    for key in ("flights", "hotels"):
        r = s.get(key)
        if not r or not r["options"]:
            continue
        lines.append("## " + key.title() + " · " + r["notes"])
        if key == "flights":
            if r.get("searched_route"):
                lines.append("Searched route · " + r["searched_route"])
            lines.append(
                "One-way fares"
                if is_one_way(s)
                else "Round-trip fares · outbound schedules shown"
            )
        lines.append(
            f'Recommended total for the party · INR {r["total_price_inr"]:,.2f}'
        )
        for i, o in enumerate(r["options"]):
            lines.append(
                ("* **Recommended** " if i == r["recommended_index"] else "* ")
                + (
                    f'{o["airline"]} {o["flight_no"]} {o.get("route","")} · {o["depart_time"]}–{o["arrive_time"]}, {o["duration"]}, {o["stops"]} stops · INR {o["price_per_person_inr"]:,.2f} per person'
                    if key == "flights"
                    else f'{o["name"]}, {o["area"]} · {o["rating"]:.1f}/5 · INR {o["price_per_night_inr"]:,.2f} per night'
                    + (
                        f' · INR {o["stay_price_inr"]:,.2f} stay · {o["rate_note"]}'
                        if o.get("stay_price_inr")
                        else ""
                    )
                )
            )
    if flight_only:
        return {"status": "completed", "final_response": "\n\n".join(lines)}
    if w := s.get("weather"):
        lines.extend(
            ["## Weather and packing", w["summary"], ", ".join(w["packing_tips"])]
        )
    if b := s.get("budget"):
        lines.extend(
            [
                "## Budget",
                *(
                    ["Partial estimate. Missing costs are excluded from the total."]
                    if b.get("partial")
                    else []
                ),
                "Food, local transport and activities are local cost estimates. Buffer is calculated.",
                "|Item|INR|\n|---|---:|\n"
                + "\n".join(f"|{k}|{v:,.0f}|" for k, v in b["breakdown"].items())
                + f'\n|**Total**|{b["total_inr"]:,.0f}|',
            ]
        )
        if b["budget_inr"] and not b.get("partial"):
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
