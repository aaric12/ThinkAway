"""Shared city spelling and airport identities. Never infer a nearby departure."""

import calendar
import re

CODES = {
    "dehradun": "DED",
    "delhi": "DEL",
    "new delhi": "DEL",
    "mumbai": "BOM",
    "bengaluru": "BLR",
    "bangalore": "BLR",
    "goa": "GOI,GOX",
    "hyderabad": "HYD",
    "chennai": "MAA",
    "kolkata": "CCU",
    "pune": "PNQ",
    "raipur": "RPR",
}
# Suggestions require confirmation and are never used for automatic resolution.
NEARBY = {"bhilai": "Raipur (RPR)"}
ALIASES = {"dehradoon": "Dehradun", "dehra dun": "Dehradun", "mubai": "Mumbai"}
IATA = {code for codes in CODES.values() for code in codes.split(",")}


def canonical(place):
    city, comma, region = place.strip().partition(",")
    city = city.strip()
    return ALIASES.get(city.casefold(), city) + comma + region


def local_code(place):
    city, _, region = canonical(place).partition(",")
    if not region and (re.fullmatch("[A-Z]{3}", city) or city.upper() in IATA):
        return city.upper()
    if region.strip().casefold() in {
        "",
        "in",
        "india",
        "uttarakhand",
        "uttarakhand, india",
    }:
        return CODES.get(city.casefold())
    return None


QUALIFIERS = (
    set("""
from to via on for in at with by and next tomorrow today this return returning
departing leaving budget one-way round-trip nonstop direct please under after
before around between starting during only without a the my go travel visit fly book take plan
or departing leaving using instead airport flights flight
""".split())
    | {
        m.casefold()
        for m in (*calendar.month_name, *calendar.month_abbr, *calendar.day_name)
    }
)


def places(query, marker):
    """Return location phrases and their positions, ignoring date ranges."""
    for match in re.finditer(rf"\b(?:{marker})\s+", query, re.I):
        words = []
        for token in query[match.end() :].split()[:5]:
            word = re.match(r"[^\W\d_][\w'’-]*", token)
            if not word or word[0].casefold() in QUALIFIERS:
                break
            words.append(word[0])
            if token != word[0]:
                break
        if words:
            raw = " ".join(words)
            yield match.start(), canonical(raw if raw.isupper() else raw.title())


def explicit_place(query, direction, extracted):
    """Prefer a stated endpoint over an unsupported model guess."""
    matches = list(places(query, direction))
    if matches:
        raw = matches[-1][1]
        if (
            extracted
            and not raw.isupper()
            and canonical(extracted).split(",")[0].casefold() == raw.casefold()
        ):
            return canonical(extracted)
        return raw
    if extracted:
        city = extracted.split(",")[0].strip()
        if re.search(rf"(?<!\w){re.escape(city)}(?!\w)", query, re.I):
            return canonical(extracted)
    return None


def departure(query, extracted):
    """Separate the ground starting location from the airport used for the flight."""
    home = list(
        places(query, r"live in|based in|starting (?:in|from)|travell?ing from")
    )
    start = home[-1][1] if home else None
    origins = list(places(query, "from"))
    destinations = list(places(query, "to"))
    preferred = list(
        places(
            query,
            r"depart(?:ing)?(?: from)?|leav(?:e|ing)(?: from)?|flying out of|departure airport(?: is|:)?",
        )
    )
    alternatives = re.search(
        r"\b(?:from|departing)\s+[^.;!?]+?\s+or\s+(?!later|earlier)", query, re.I
    )
    # A clarification is explicitly labeled when merging a short answer.
    confirmed = list(places(query, r"confirmed departure airport:"))
    if confirmed:
        return (
            start or (origins[0][1] if origins and not alternatives else None),
            confirmed[-1][1],
            False,
        )
    if alternatives or len({name for _, name in preferred}) > 1:
        return start, None, True
    if preferred:
        airport = preferred[-1][1]
        if origins and origins[0][1] != airport:
            start = start or origins[0][1]
        return start, airport, False
    if len({name for _, name in origins}) > 1:
        # "from A to B from C" specifies the departure after the destination.
        if (
            len(origins) == 2
            and destinations
            and origins[0][0] < destinations[0][0] < origins[1][0]
        ):
            return origins[0][1], origins[1][1], False
        return start, None, True
    if start and not origins:
        return start, None, False
    return start, explicit_place(query, "from", extracted), False
