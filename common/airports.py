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
    region = region.strip().casefold()
    if region in {"", "in", "india"} or (
        city.casefold() == "dehradun"
        and region in {"uttarakhand", "uttarakhand, india"}
    ):
        return CODES.get(city.casefold())
    return None


QUALIFIERS = (
    set("""
from to via on for in at with by and next tomorrow today this return returning
departing leaving budget one-way round-trip nonstop direct please under after
before around between starting during only without a the my go travel visit fly book take plan
or departing leaving using instead airport flights flight then returning
estimates estimate costs prices cost price information verified unverified data
suggestions assumptions facts recommendations sources actual estimated approximate reliable unofficial rough other different online reports reviews options evidence unknown tentative confirmed possible personal experience advice
reach get see compare distinguish include avoid explore photograph spend enjoy experience
my our your their daily total travelers travellers interests dates departure
via clearly arriving arrival fly flying drive driving road continue onward stay staying
please starting long weekend food photography hotels weather sightseeing prefer
make local visit tour book choose check find take show add
""".split())
    | {
        m.casefold()
        for m in (*calendar.month_name, *calendar.month_abbr, *calendar.day_name)
    }
)


def plausible(place):
    if not place or len(place) > 120:
        return False
    parts = place.split(",")
    return all(
        re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[.'’ -])*", part.strip())
        and part.strip().split()[0].casefold() not in QUALIFIERS
        for part in parts
    )


def places(query, marker):
    """Return location phrases and their positions, ignoring date ranges."""
    for match in re.finditer(rf"\b(?:{marker})\s+", query, re.I):
        prefix = query[: match.start()].lower().rstrip()
        if re.search(
            r"\b(?:distinguish|differentiate|separate|distinguishing)\b[^.;!?\n]{0,65}$",
            prefix,
        ) or re.search(
            r"\b(?:according|want|like|need|prefer|access|up|subject|due|how|similar|compared|try)\s*$",
            prefix,
        ):
            continue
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
            name = canonical(raw if raw.isupper() else raw.title())
            # Retain comma-qualified administrative names, stopping at request fields.
            tail = query[match.end() + len(raw) :]
            for _ in range(2):
                region = re.match(
                    r",\s*([^\W\d_][^\W\d_’'-]*(?:[ \t]+[^\W\d_][^\W\d_’'-]*){0,3})",
                    tail,
                )
                if not region:
                    break
                words = []
                for word in region[1].split():
                    if word.casefold() in QUALIFIERS or word.casefold() in {
                        "beaches",
                        "temples",
                        "history",
                        "nature",
                        "culture",
                        "hiking",
                        "vegetarian",
                        "handicrafts",
                        "traditional",
                        "mid",
                        "cheap",
                        "luxury",
                        "including",
                        "focusing",
                        "flying",
                        "traveling",
                        "staying",
                        "i",
                        "we",
                    }:
                        break
                    words.append(word)
                if (
                    not words
                    or len(words) != len(region[1].split())
                    and not words[0][0].isupper()
                ):
                    break
                name += ", " + " ".join(words).title()
                tail = tail[region.end() :]
            if plausible(name):
                yield match.start(), name


def explicit_place(query, direction, extracted):
    """Prefer a stated endpoint over an unsupported model guess."""
    matches = list(places(query, direction))
    label = "origin" if direction == "from" else "destination"
    labeled = list(places(query, rf"{label}(?: city)?(?: is|:)"))
    if labeled:
        return labeled[-1][1]
    if matches:
        raw = matches[-1][1]
        if (
            extracted
            and not raw.isupper()
            and extracted.casefold() in query.casefold()
            and canonical(extracted).split(",")[0].casefold() == raw.casefold()
        ):
            return canonical(extracted)
        return raw
    if plausible(extracted) and direction != "from":
        city = extracted.split(",")[0].strip()
        if re.search(rf"(?<!\w){re.escape(city)}(?!\w)", query, re.I):
            return (
                canonical(extracted)
                if extracted.casefold() in query.casefold()
                else canonical(city)
            )
    return None


def departure(query, extracted):
    """Separate the ground starting location from the airport used for the flight."""
    home = list(
        places(query, r"live in|based in|starting (?:in|from)|travell?ing from")
    )
    start = home[-1][1] if home else None
    origins = list(places(query, "from"))
    labeled = list(places(query, r"origin(?: city)?(?: is|:)"))
    if labeled:
        start = start or labeled[0][1]
    destinations = list(places(query, "to"))
    preferred = list(
        places(
            query,
            r"depart(?:ing)?(?: from)?|leav(?:e|ing)(?: from)?|flying out of|departure airport(?: is|:)?",
        )
    )
    alternatives = re.search(
        r"\b(?:from|departing)\s+(?:(?!\bto\b)[^.;!?])+?\s+or\s+(?!later|earlier)",
        query,
        re.I,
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
            and re.fullmatch(
                r"to\s+" + re.escape(destinations[0][1]) + r"[.,;!?\s]*",
                query[destinations[0][0] : origins[1][0]],
                re.I,
            )
        ):
            return origins[0][1], origins[1][1], False
        return start, None, True
    if labeled:
        if any(x[1].casefold() != start.casefold() for x in labeled + origins):
            return start, None, True
        return None, start, False
    if start and origins and start.casefold() == origins[0][1].casefold():
        return None, start, False
    if start and not origins:
        return start, None, False
    return start, explicit_place(query, "from", extracted), False


def arrival(query, extracted):
    """Return the final place separately from a traveler-specified air endpoint."""
    confirmed = list(places(query, r"confirmed arrival airport:"))
    airports = list(
        places(
            query,
            r"arrival airport(?: is|:)?|(?:fly|flying|flight|land|landing) (?:into|in)",
        )
    )
    legs = list(places(query, "to"))
    ground = list(
        places(
            query,
            r"(?:drive|driving|road transfer|travel by road|continue by road|transfer|taxi|cab) (?:onward )?to",
        )
    )
    final = explicit_place(query, "to", extracted)
    if ground:
        final = ground[-1][1]
        airports.extend(x for x in legs if x[0] < ground[-1][0])
    if confirmed:
        return final, confirmed[-1][1], False
    if "confirmed destination:" in query.casefold():
        return final, None, False
    if re.search(
        r"\bto\s+(?:(?!\bfrom\b)[\w'’ -])+?\s+or\s+(?!later|earlier)", query, re.I
    ):
        return None, None, True
    if len({x[1].casefold() for x in airports}) > 1:
        return final, None, True
    if len({x[1].casefold() for x in legs}) > 1 and not ground:
        return None, None, True
    return final, airports[-1][1] if airports else None, False
