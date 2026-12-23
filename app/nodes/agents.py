import asyncio
import json
import logging
import re
import time
from datetime import date, timedelta
from statistics import median

from app import prompts
from common.airports import local_code, plausible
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
    items = {key: round(value, 2) for key, value in items.items()}
    items["buffer"] = round(sum(items.values()) * 0.1)
    total = round(sum(items.values()), 2)
    missing = []
    if not rates:
        missing.append("local expenses")
    if not items["flights"]:
        missing.append("flights / intercity travel")
    if n > 1 and not items["hotel"] and ("hotels" in s or "selected_agents" in s):
        missing.append("accommodation")
    hotel = s.get("hotels") or {}
    if hotel.get("options"):
        note = (
            hotel["options"][hotel.get("recommended_index", 0)].get("rate_note") or ""
        )
        if note.startswith(
            ("Tax and fee inclusion unconfirmed", "Excludes taxes and fees")
        ):
            missing.append("hotel taxes and fees")
    if c.get("starting_city"):
        missing.append("transfer to departure airport")
    if c.get("arrival_airport"):
        missing.append("onward ground transfer")
    if is_one_way(s) and "itinerary" in s.get("selected_agents", []):
        missing.append("return travel")
    partial = bool(missing)
    return BudgetResult(
        breakdown=items,
        partial=partial,
        missing_costs=missing,
        per_person_inr=round(total / c["travelers"], 2),
        total_inr=total,
        budget_inr=b,
        within_budget=total <= b if b and not partial else None,
        difference_inr=round(b - total, 2) if b and not partial else None,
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
        if name == "flight" and c.get("arrival_airport"):
            args["destination"] = c["arrival_airport"]
        if (
            name in ("hotel", "weather")
            and s.get(key, {}).get("request") == args
            and agent_status(s, name) == "Complete"
        ):
            return {}
        errors = []
        outcome = "Failed"
        unavailable = name + " data unavailable"
        try:
            if not plausible(args["destination"]) or (
                name == "flight" and not plausible(args["origin"])
            ):
                raise ValueError("Invalid endpoint")
            if tool and name != "budget" and all(v is not None for v in args.values()):
                choice = await ask(
                    getattr(prompts, name.upper()),
                    {"tool_arguments": args},
                    tool=tool,
                )
                if choice and choice != tool.name:
                    raise ValueError("Unexpected tool")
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
            if name == "weather" and data.get("error") == "location_confirmation":
                return {
                    "weather": {
                        "daily": [],
                        "needs_region": True,
                        "outcome": "Unavailable",
                        "summary": "Ambiguous location.",
                    },
                    "trace": ["weather: ambiguous location"],
                }
            if name == "flight" and data.get("error") == "airport_confirmation":
                field = data.get("field")
                if field not in {"origin", "arrival_airport"}:
                    raise ValueError()
                role = "departure" if field == "origin" else "arrival"
                place = args["origin" if field == "origin" else "destination"]
                question = f"Which {role} airport should I use for {place}? Enter a confirmed airport city or IATA code."
                candidates = [
                    v
                    for v in data.get("candidates", [])
                    if isinstance(v, str) and re.fullmatch(r"[A-Z]{3}", v)
                ]
                if candidates:
                    question += (
                        " SerpApi lists "
                        + ", ".join(candidates[:3])
                        + ". Check ground access before confirming."
                    )
                if "itinerary" in s.get("selected_agents", []):
                    question += " Or reply ‘skip flights’ for a partial estimate."
                return dict(
                    needs_clarification=True,
                    clarification_field=field,
                    clarification_question=question,
                    clarification_context=s["user_query"],
                    flights={
                        "options": [],
                        "total_price_inr": 0,
                        "notes": question,
                        "outcome": "Unavailable",
                    },
                    trace=["flight: airport clarification"],
                )
            if data.get("error") == "provider_limit":
                unavailable += {
                    "external": " · external provider rate limit (HTTP 429). Please try later.",
                    "internal": " · ThinkAway request limit reached. Please try later.",
                }.get(
                    data.get("reason"),
                    " · provider request limit reached. Please try again later.",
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
                if not settings.USE_MOCK_DATA and (
                    data.get("notes", "").lower().startswith(("mock", "simulated"))
                    or any(day.get("basis") == "Simulated" for day in days)
                ):
                    raise ValueError("Unexpected simulated weather")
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
                if unavailable == "weather data unavailable":
                    msg += ". Check the town, district and country or retry later."
                    errors[-1] = msg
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
            # Model selects priorities only. All amounts and copy come from Python.
            choices = {
                "activities": "Skip paid activities",
                "local_transport": "Walk where safe instead of paid local transport",
            }
            for category in sorted(
                choices, key=lambda k: k.split("_")[-1] not in (tips or "").lower()
            ):
                if saving := result.breakdown[category]:
                    result.suggestions.append(
                        f"{choices[category]} to save up to INR {saving:g}."
                    )
        line = f"{name}: {time.monotonic()-start:.2f}s"
        logging.info(line)
        payload = result.model_dump()
        if name in ("hotel", "weather"):
            payload["request"] = args
        if errors and any(e.startswith(name + " data") for e in errors):
            payload["outcome"] = outcome
        return {key: payload, "errors": errors, "trace": [line]}

    return node


# Only render suggestions we can express without unsupported local facts.
# A model can rank themes, never write the prices, airport, dates or place names.
THEMES = {
    "photography": (
        "Photography walk",
        "Ask permission before portraits and check camera restrictions.",
    ),
    "architecture": (
        "Architecture walk",
        "Study building details from public spaces. Ask before entering.",
    ),
    "handicrafts": (
        "Local handicrafts",
        "Ask a local host about artisan visits and confirm availability.",
    ),
    "culture": (
        "Cultural orientation",
        "Ask a community guide about customs and visitor etiquette.",
    ),
    "vegetarian": (
        "Vegetarian food",
        "Confirm ingredients and cooking preferences with the kitchen.",
    ),
    "food": ("Local food", "Ask about regional dishes and check dietary needs."),
    "beach": (
        "Beach walk",
        "Check access and water safety locally before setting out.",
    ),
    "market": ("Market visit", "Ask whether a market is operating before heading out."),
    "history": ("Heritage walk", "Ask locally about accessible heritage sites."),
    "nature": ("Nature walk", "Check trail access and conditions first."),
    "indoor": (
        "Indoor activities",
        "Ask about available indoor exhibits or workshops.",
    ),
    "walk": (
        "Local walk",
        "Choose a short public route after checking local conditions.",
    ),
}


async def itinerary(s):
    c = s["constraints"]
    n = c["num_days"]
    feedback = s.get("feedback", "")
    previous = s.get("itinerary", "")
    prompt = prompts.PLAN.format(revision_block=prompts.CHANGE if previous else "")
    payload = {
        k: c.get(k)
        for k in (
            "destination",
            "start_date",
            "end_date",
            "num_days",
            "travelers",
            "style",
            "interests",
        )
    }
    payload.update(themes=list(THEMES), weather=s.get("weather", {}).get("daily", []))
    if previous:
        payload.update(previous_draft=previous, feedback=feedback)
    response = await ask(
        prompt, payload, temperature=0.4, max_tokens=min(16000, 256 + 32 * n)
    )
    ranked = {
        int(d): theme.lower()
        for d, theme in re.findall(
            r"(?im)^##\s+Day\s+(\d+)\s*[-–:]\s*(\w+)\s*$", response or ""
        )
        if theme.lower() in THEMES
    }
    interests = " ".join(c.get("interests", [])).lower()
    preferred = [k for k in THEMES if k in interests]
    if not preferred:
        preferred = ["walk", "market", "food"]
    target = re.search(r"\bday\s+(\d+)\b", feedback, re.I)
    old = previous.split("\n\n## Day ")
    start = date.fromisoformat(c["start_date"]) if c.get("start_date") else None
    lines = [
        f'{n} days · {n-1} nights · {c["destination"]}\n\nSuggested activities only. Verify access, availability and travel times locally.'
    ]
    for i in range(n):
        if target and int(target[1]) != i + 1 and len(old) == n + 1:
            lines.append("## Day " + old[i + 1].split("\n\nChanges made")[0])
            continue
        current = str(start + timedelta(days=i)) if start else ""
        wet = any(
            d["date"] == current
            and d["condition"] == "Rain"
            and d.get("basis") == "Forecast"
            for d in payload["weather"]
        )
        theme = ranked.get(i + 1, preferred[i % len(preferred)])
        if wet:
            theme = "indoor"
        if feedback:
            theme = next(
                (
                    k
                    for k in THEMES
                    if k in feedback.lower()
                    and not re.search(rf"(?:no|less|fewer|avoid)\s+{k}", feedback, re.I)
                ),
                theme,
            )
        title, activity = THEMES[theme]
        day = [f"## Day {i+1} - {title} · {current}"]
        if i == 0:
            day.append(
                "- Arrival · Reserve time for the journey and ground transfer. Confirm connections before planning activities."
            )
        else:
            day.append(
                "- Morning · Check local conditions and confirm access before heading out."
            )
        day.append(f"- If time permits · {activity}")
        if i == n - 1:
            day.append(
                "- Departure · Allow time for checkout and onward travel. Verify transfer arrangements before leaving."
            )
        else:
            day.append(
                "- Evening · "
                + (
                    THEMES["vegetarian"][1]
                    if "vegetarian" in interests
                    else "Choose a nearby meal and rest."
                )
            )
        lines.append("\n".join(day))
    if previous:
        note = (
            feedback
            if re.fullmatch(r"[a-zA-Z ,.-]+", feedback)
            and not re.search(
                r"airport|cost|budget|night|hour|price|transfer|rupee", feedback, re.I
            )
            else "Updated activity preferences"
        )
        lines.append("Changes made · Requested preference · " + note)
    return {"itinerary": "\n\n".join(lines), "status": "awaiting_approval"}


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
        # Approval accepts a partial itinerary only when the missing search
        # was attempted and its failure is disclosed in the saved plan.
        for service in ("weather", "hotel", "flight"):
            if any(
                msg.startswith(service + " data unavailable")
                for msg in s.get("errors", [])
            ):
                required.discard(service)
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
    if c.get("arrival_airport"):
        lines.append(
            f'Arrival airport · {c["arrival_airport"]}. Onward transfer to {c["destination"]} not priced. Confirm the route and timing locally.'
        )
    for key in ("flights", "hotels"):
        r = s.get(key)
        if not r or not r["options"]:
            continue
        lines.append("## " + key.title() + " · " + r["notes"])
        if key == "hotels":
            lines.append(f'{r["nights"]} hotel nights · room prices cover the group.')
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
                f'Party of {c["travelers"]} · all line items are group amounts.',
                *(
                    [
                        f'Average per traveler for included costs · INR {b["per_person_inr"]:,.2f}.'
                    ]
                    if b.get("per_person_inr") is not None
                    else []
                ),
                *(
                    ["Excluded from total · " + ", ".join(b["missing_costs"])]
                    if b.get("missing_costs")
                    else []
                ),
                *(
                    ["Partial estimate. Missing costs are excluded from the total."]
                    if b.get("partial")
                    else []
                ),
                "Food, local transport and activities are local cost estimates. Buffer is calculated.",
                "|Item|INR|\n|---|---:|\n"
                + "\n".join(
                    f"|{k}|{v:,.2f}|"
                    for k, v in b["breakdown"].items()
                    if v or k == "buffer"
                )
                + f'\n|**Total**|{b["total_inr"]:,.2f}|',
            ]
        )
        if b["budget_inr"] and not b.get("partial"):
            lines.append(
                f'{abs(b["difference_inr"]):,.2f} INR '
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
        lines.append(
            "Suggested precaution · "
            + (
                "Carry water."
                if "water" in tip.casefold()
                else "Check local access and ask before photographing people."
            )
        )
    if s.get("errors"):
        lines.extend(["## Notes", *s["errors"]])
    return {"status": "completed", "final_response": "\n\n".join(lines)}
