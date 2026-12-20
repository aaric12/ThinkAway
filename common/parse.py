import calendar
import math
import re
from datetime import date, timedelta

from .schemas import TripConstraints


def parse(query, today=None):
    today = today or date.today()
    q = re.sub(r"(?<=\d),(?=\d)", "", query.lower())

    def match(pattern, default=""):
        m = re.search(pattern, q)
        return m[1] if m else default

    city = match(
        r"\b(?:in|to|near|for|visit|around) ([a-z]+(?: (?:delhi|york|pradesh|nadu))?)\b"
    )
    if city in ("a", "the", "my", "me", "this", "next", "no", "two"):
        city = ""
    places = re.findall(r"\b(?:in|to|near|visit|around) ([a-z]+)", q)
    places = [
        v
        for v in places
        if v not in {m.lower() for m in calendar.month_name}
        and v not in ("the", "a", "my", "this", "next", "no")
    ]
    if places and (not city or city in {m.lower() for m in calendar.month_name}):
        city = places[0]
    origin = match(r"\bfrom ([a-z]+(?: delhi)?)")
    assumptions = []
    days = int(match(r"(\d+)[ -]*days?", 3))
    if re.search(r"\d+ nights?", q):
        days = int(match(r"(\d+) nights?", 2)) + 1
    start = today + timedelta(days=30)
    iso = match(r"(\d{4}-\d\d-\d\d)")
    month = next(
        (
            i
            for i, m in enumerate(calendar.month_name)
            if i and re.search(r"\b" + m.lower() + r"\b", q)
        ),
        0,
    )
    if iso:
        start = date.fromisoformat(iso)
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
        destination=city.title() + ", India" if city else None,
        origin=origin.title() or None,
        travelers=int(match(r"(\d+) (?:people|travelers|travellers|adults)", 1)),
        num_days=days,
        start_date=str(start),
        end_date=str(start + timedelta(days=days - 1)),
        budget_inr=budget,
        interests=[
            i
            for i in ("beaches", "food", "temples", "history", "nature", "hiking")
            if i in q
        ],
        style="budget" if "cheap" in q else "luxury" if "luxury" in q else "mid",
        assumptions=assumptions,
    )


def normalize(c, q):
    defaults = parse(q)
    if not c.start_date:
        c.start_date = defaults.start_date
        c.assumptions.extend(defaults.assumptions)
    c.num_days = c.num_days or defaults.num_days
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
