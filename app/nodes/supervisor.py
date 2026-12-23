import re
from datetime import date

from app.prompts import SUP
from common.airports import (
    NEARBY,
    arrival,
    departure,
    explicit_place,
    local_code,
    plausible,
)
from common.config import settings
from common.llm import ask
from common.parse import normalize, parse, calendar_range
from common.schemas import SupervisorPlan

ORDER = ["flight", "hotel", "weather", "budget", "itinerary"]


def repair(names, q):
    selected = set(names)
    if "budget" in selected:
        selected.update(("flight", "hotel"))
    if "itinerary" in selected:
        selected.update(("weather", "hotel"))
    # Honor grouped exclusions even when dependency repair adds multiple domains.
    excluded = re.findall(
        r"\b(?:no|without|skip|exclude)\s+((?:flights?|hotels?|weather|budget|itinerary)"
        r"(?:\s*(?:,|and|or)\s*(?:flights?|hotels?|weather|budget|itinerary))*)\b",
        q.lower(),
    )
    return [
        a for a in ORDER if a in selected and not any(a in group for group in excluded)
    ]


def requested_services(q):
    """Recover explicit service requests even when structured extraction omits them."""
    text = q.lower()
    names = [name for name in ORDER if re.search(rf"\b{name}s?\b", text)]
    if re.search(r"\b(?:accommodation|lodging)\b", text):
        names.append("hotel")
    if re.search(r"\bforecast\b", text):
        names.append("weather")
    if "flight" in names and not re.search(
        r"\b(?:budget breakdown|trip budget|budget planning)\b", text
    ):
        names = [n for n in names if n != "budget"]
    allowed = repair(names, q)
    return [n for n in allowed if n in names]


def select_services(names, q):
    explicit = requested_services(q)
    full = re.search(
        r"\b(?:plan|organize|build|create)\b.*\b(?:trip|holiday|vacation|tour)\b",
        q,
        re.I | re.S,
    )
    if full and not re.search(r"\bonly\b", q, re.I):
        return repair(ORDER, q)
    if (
        explicit
        and not full
        and any(k in explicit for k in ("flight", "hotel", "weather"))
    ):
        return repair(explicit, q)
    return repair([*names, *explicit], q)


async def supervisor(s):
    q = s["user_query"]
    plan = await ask(SUP.format(today=date.today()), q, SupervisorPlan)
    try:
        if not plan:
            text = q.lower()
            selected = [a for a in ORDER if a in text]
            only = re.search(
                r"\b(?:only\s+(flights?|hotels?|weather|itinerary|budget)|(flights?|hotels?|weather|itinerary|budget)\s+only)\b",
                text,
            )
            if only:
                selected = [(only[1] or only[2]).rstrip("s")]
            elif re.search("how much|cost", text):
                selected = ["budget"]
            elif (
                re.search(r"\b(?:plan|trip|holiday|vacation|tour)\b", text)
                or not selected
            ):
                selected = ORDER
            plan = SupervisorPlan(
                constraints=parse(q),
                selected_agents=selected,
                reasoning="Matched requested travel services and dependencies.",
            )
        c = normalize(plan.constraints, q)
    except (OverflowError, ValueError):
        return dict(
            needs_clarification=True,
            clarification_question="Please start again with valid dates, 1–366 days, 1–100 travelers and a positive INR budget.",
            constraints={},
            selected_agents=[],
            routing_reason="Invalid trip details",
            trace=["supervisor: invalid"],
        )
    agents = select_services(plan.selected_agents, q)
    # Never publish free-form model claims as routing evidence.
    plan.reasoning = "Selected services based on your request: " + ", ".join(agents)
    c["destination"] = explicit_place(q, "to", c["destination"]) or explicit_place(
        q, "to", parse(q).destination
    )
    field = ""
    ambiguous = False
    question = ""
    if "flight" in agents:
        before = (c["origin"], c["destination"])
        c["starting_city"], c["origin"], ambiguous = departure(q, c["origin"])
        if agents == ["flight"]:
            # A departure date alone specifies a one-way search, not a three-day stay.
            if not re.search(
                r"\b(?:round[ -]?trip|return(?:ing)?|back|\d+\s*(?:days?|nights?))\b",
                q,
                re.I,
            ) and not calendar_range(q):
                c["end_date"] = None
            c["style"] = None
            c["num_days"] = None
            c["interests"] = []
            c["notes"] = None
            c["assumptions"] = [
                a for a in c["assumptions"] if a == "Start assumed 30 days from today"
            ]
            if not c["end_date"]:
                c["assumptions"].append("One-way search. No return date requested.")

        c["destination"], c["arrival_airport"], ambiguous_arrival = arrival(
            q, c["destination"]
        )
        if (
            c["arrival_airport"]
            and c["destination"]
            and c["arrival_airport"].split(",")[0].casefold()
            == c["destination"].split(",")[0].casefold()
        ):
            c["arrival_airport"] = None
        if (
            not c.get("origin")
            and not ambiguous
            and c.get("starting_city")
            and local_code(c["starting_city"])
        ):
            c["origin"] = c["starting_city"]
            c["starting_city"] = None
        if before != (c["origin"], c["destination"]):
            plan.reasoning = "Using the locations explicitly given in your request."
            for old, new in zip(before, (c["origin"], c["destination"])):
                if old and old != new:
                    c["assumptions"] = [
                        a
                        for a in c["assumptions"]
                        if old.split(",")[0].casefold() not in a.casefold()
                    ]

    if not agents:
        question = "Which travel service would you like me to search?"
    elif "flight" in agents and ambiguous_arrival:
        field = "destination"
        question = "Which single final destination should I use? Specify any arrival airport separately."
    elif not plausible(c["destination"]):
        field = "destination"
        question = "Where would you like to go?"
    elif "flight" in agents and not c["origin"]:
        field = "origin"
        question = (
            "Which departure airport should I search? Enter one city or airport code."
            if ambiguous or agents == ["flight"]
            else "Which city are you leaving from?"
        )
    elif "flight" in agents:
        for field, role in (
            ("origin", "departure"),
            ("arrival_airport" if c["arrival_airport"] else "destination", "arrival"),
        ):
            city = c[field].split(",")[0].casefold()
            if city in NEARBY:
                question = f"Which {role} airport should I use for {c[field]}? {NEARBY[city]} is a nearby option. Enter one city or airport code to confirm."
            elif (
                settings.USE_MOCK_DATA
                and agents == ["flight"]
                and not local_code(c[field])
            ):
                question = f"Please confirm the {role} airport for {c[field]} with its three-letter code."
            if question:
                if field == "origin" and not c["starting_city"]:
                    c["starting_city"] = c[field]
                if field == "destination":
                    field = "arrival_airport"
                c[field] = None
                break
    if "flight" not in agents:
        c["origin"] = departure(q, c.get("origin"))[1]
    return dict(
        constraints=c,
        selected_agents=agents,
        routing_reason=plan.reasoning,
        clarification_field=field if question else "",
        clarification_context=q if question else "",
        needs_clarification=bool(question),
        clarification_question=question,
        trace=["supervisor: " + ",".join(agents)],
    )
