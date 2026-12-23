import calendar
import math
import re
from datetime import date, timedelta

from .airports import explicit_place, places as geo_phrases
from .schemas import TripConstraints


def calendar_range(text):
    months = "|".join(calendar.month_name[1:])
    m = re.search(
        rf"\b({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:[-–—]|to|through)\s*(?:({months})\s+)?(\d{{1,2}})(?:st|nd|rd|th)?[,]?\s+(\d{{4}})\b",
        text,
        re.I,
    )
    if m:
        first, last = (
            list(calendar.month_name).index(x.title()) for x in (m[1], m[3] or m[1])
        )
        return date(int(m[5]) - int(last < first), first, int(m[2])), date(
            int(m[5]), last, int(m[4])
        )
    dates = re.findall(r"\b\d{4}-\d\d-\d\d\b", text)
    if len(dates) == 2:
        return tuple(map(date.fromisoformat, dates))


def parse(query, today=None):
    today = today or date.today()
    q = re.sub(r"(?<=\d),(?=\d)", "", query.lower())

    def match(pattern, default=""):
        m = re.search(pattern, q)
        return m[1] if m else default

    # Treat a conjunction as a second stop only when it follows a place.
    place = r"[a-z]+(?: (?:delhi|york|pradesh|nadu))?"
    excluded = {m.lower() for m in calendar.month_name} | {
        "the",
        "a",
        "my",
        "me",
        "this",
        "next",
        "no",
        "two",
        "food",
        "beaches",
        "history",
        "temples",
        "nature",
        "hiking",
        "hotels",
        "flights",
        "from",
        "in",
        "to",
        "then",
    }
    places = []
    for candidate in re.finditer(rf"\b(?:in|to|near|for|visit|around) ({place})\b", q):
        name = candidate[1]
        if name in excluded:
            continue
        places.append(name)
        second = re.match(rf" (?:and|then) ({place})\b", q[candidate.end() :])
        if second and second[1] not in excluded:
            places.append(second[1])
    city = places[0] if places else ""
    if city in {
        "goa",
        "delhi",
        "new delhi",
        "mumbai",
        "pune",
        "jaipur",
        "kerala",
        "manali",
        "chennai",
        "bengaluru",
        "kolkata",
        "hyderabad",
    }:
        city += ", India"
    origin = explicit_place(query, "from", None)
    route = explicit_place(query, "to", None)
    if not route:
        route = next(
            (
                name
                for _, name in geo_phrases(query, r"in|near|visit|around|for")
                if name.split(",")[0].casefold() not in excluded
            ),
            None,
        )
    if route and city.split(",")[0].casefold() != route.casefold():
        city = route
    assumptions = []
    days = int(match(r"(\d+)[ -]*days?", 3))
    if re.search(r"\d+ nights?", q):
        days = int(match(r"(\d+) nights?", 2)) + 1
    start = today + timedelta(days=30)
    dates = re.findall(r"\d{4}-\d\d-\d\d", q)
    month = next(
        (
            i
            for i, m in enumerate(calendar.month_name)
            if i and re.search(r"\b" + m.lower() + r"\b", q)
        ),
        0,
    )
    span = calendar_range(query)
    if span:
        start, end = span
        days = (end - start).days + 1
    elif dates:
        start = date.fromisoformat(dates[0])
        if len(dates) > 1:
            days = (date.fromisoformat(dates[1]) - start).days + 1
    elif month:
        start = date(today.year + int(month <= today.month), month, 1)
        if city == calendar.month_name[month].lower():
            city = ""
    elif "next month" in q:
        start = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    elif "next week" in q and "weekend" not in q:
        start = today + timedelta(days=7 - today.weekday())
        if "day" not in q:
            days = 7
    elif "weekend" in q:
        start = today + timedelta(days=(5 - today.weekday()) % 7)
        days = 3 if "long" in q else 2
    elif "tomorrow" in q:
        start = today + timedelta(days=1)
    else:
        assumptions.append("Start assumed 30 days from today")
    amount = re.search(
        r"(?:budget(?: of)?|inr|₹|rs\.?)\s*(?:inr|₹)?\s*(\d+(?:\.\d+)?)\s*(lakh|k)?", q
    ) or re.search(r"(\d+(?:\.\d+)?)\s*(lakh|k|rupees|inr)\b", q)
    budget = (
        float(amount[1]) * {"k": 1000, "lakh": 100000}.get(amount[2], 1)
        if amount
        else None
    )
    if budget is not None and not 0 < budget < 1e12:
        raise ValueError("Invalid budget")
    if not 1 <= days <= 366:
        raise ValueError("Invalid duration")
    return TripConstraints(
        notes="Also mentioned: " + ", ".join(places[1:]) if len(places) > 1 else None,
        destination=city.title() or None,
        origin=origin,
        travelers=int(
            match(
                r"travell?ers\s*:\s*(\d+)",
                match(r"(\d+) (?:people|travelers|travellers|adults)", 1),
            )
        ),
        num_days=days,
        start_date=str(start),
        end_date=str(start + timedelta(days=days - 1)),
        budget_inr=budget,
        interests=[
            i
            for i in (
                "beaches",
                "food",
                "temples",
                "history",
                "nature",
                "hiking",
                "photography",
                "culture",
                "traditional architecture",
                "handicrafts",
                "vegetarian food",
            )
            if i in q
        ],
        style="budget" if "cheap" in q else "luxury" if "luxury" in q else "mid",
        assumptions=assumptions,
    )


def normalize(c, q):
    defaults = parse(q)
    c.assumptions = [
        a for a in defaults.assumptions if c.start_date == defaults.start_date
    ]
    if (
        defaults.destination
        and ", " in defaults.destination
        and defaults.destination.casefold() in q.casefold()
    ):
        c.destination = defaults.destination
    c.notes = defaults.notes
    c.arrival_airport = None
    c.starting_city = None
    c.interests = list(
        dict.fromkeys(
            [i for i in c.interests if i.casefold() in q.casefold()]
            + defaults.interests
        )
    )
    if defaults.budget_inr is not None:
        c.budget_inr = defaults.budget_inr
    if re.search(r"\d+\s+(?:people|adults|travell?ers)|travell?ers\s*:\s*\d+", q, re.I):
        c.travelers = defaults.travelers
    if calendar_range(q):
        c.start_date, c.end_date = defaults.start_date, defaults.end_date
    if not c.start_date:
        c.start_date = defaults.start_date
        c.assumptions.extend(defaults.assumptions)
    if c.end_date:
        c.num_days = (
            date.fromisoformat(c.end_date) - date.fromisoformat(c.start_date)
        ).days + 1
    if c.num_days is None:
        c.num_days = defaults.num_days
    if (
        not 1 <= c.num_days <= 366
        or not 1 <= c.travelers <= 100
        or (
            c.budget_inr is not None
            and not (math.isfinite(c.budget_inr) and 0 < c.budget_inr < 1e12)
        )
    ):
        raise ValueError("Invalid trip constraints")
    c.end_date = str(date.fromisoformat(c.start_date) + timedelta(days=c.num_days - 1))
    c.style = c.style or "mid"
    return c.model_dump()
