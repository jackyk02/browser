"""Turn a free-form request into trip fields for the person to check.

A small chat model reads the wording; this code does the date arithmetic and
drops anything invalid. Nothing here chooses a browser action.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import httpx

from . import stay as stays
from .wording import (
    MAX_DAYS,
    MONTH,
    OFFSET_WORDS,
    RELATIVE,
    assumed_day,
    explicit_days,
    find_day,
    match_template,
    shift,
    stated,
)

ISLANDS = {"big island": "Kailua-Kona", "kona": "Kailua-Kona", "maui": "Kahului", "kauai": "Lihue",
           "oahu": "Honolulu", "bali": "Denpasar"}
# Codes the chat model may leave as they are.
AIRPORTS = {code: city for city, codes in {
    "New York": "NYC JFK LGA EWR", "London": "LON LHR LGW STN LTN LCY", "Tokyo": "TYO NRT HND NARITA HANEDA",
    "Chicago": "CHI ORD MDW", "Los Angeles": "LAX", "San Francisco": "SFO SF", "Paris": "PAR CDG ORY",
    "Washington": "WAS IAD DCA", "Milan": "MIL MXP LIN", "Rome": "ROM FCO CIA", "Boston": "BOS", "Seattle": "SEA",
    "Miami": "MIA", "Atlanta": "ATL", "Dallas": "DFW DAL", "Denver": "DEN", "Houston": "IAH HOU", "Toronto": "YYZ YTO",
    "Vancouver": "YVR", "Osaka": "OSA KIX", "Seoul": "SEL ICN GMP", "Singapore": "SIN", "Hong Kong": "HKG",
    "Dubai": "DXB", "Amsterdam": "AMS", "Frankfurt": "FRA", "Madrid": "MAD", "Barcelona": "BCN", "Sydney": "SYD",
    "Melbourne": "MEL", "Honolulu": "HNL", "Kailua-Kona": "KOA KONA", "Kahului": "OGG", "Las Vegas": "LAS",
}.items() for code in codes.split()}
AIRLINES = {"BA": "British Airways", "AA": "American", "UA": "United", "DL": "Delta", "LH": "Lufthansa",
            "AF": "Air France", "KLM": "KLM", "ANA": "ANA", "JAL": "Japan Airlines", "WN": "Southwest"}
CABIN_WORDS = r"\bfirst\b|\bbusiness\b|\bpremium\b"
CABINS = ("economy", "premium economy", "business", "first")
# What the chat model may fill in, with the value meaning "not stated". Each default also gives the accepted
# type; None means text.
TEMPLATE = {
    "english": None,
    "origin": None, "destination": None, "depart_words": None, "depart_offset_days": 0, "return_words": None,
    "return_offset_days": 0, "nights": 0, "nonstop": False, "max_price": 0, "currency": "USD", "airline": None,
    "carry_on": False, "leave_before_hour": 0, "leave_after_hour": 0, "arrive_before_hour": 0, "passengers": 1,
    "cabin": "economy", "other_wishes": [],
}
RULES = """You fill in a flight search form from what a traveller writes. The wording may be casual, misspelled or in \
another language. It may ask for a hotel too: use only what concerns the flights. Reply with one JSON object only, \
with every key of the form you are given.
- english: the message translated to English when it is in another language, otherwise null.
- origin, destination: English city names as Google Flights spells them (NYC and JFK are New York, SF is \
San Francisco, LAX is Los Angeles). For an island, give the \
city of its main airport. If several places are offered, use the first. Someone who lives or is in a city \
leaves from it. null if not stated; never guess.
- depart_words, return_words: copy the words that give the day; do not work out the date. \
Examples: "Jan 14", "3/12", "next Friday", "tomorrow", "in two weeks", "the 15th", "next weekend". For "Feb 12-16" \
use "Feb 12" and "Feb 16". For a weekend trip use the weekend words in both. In another language, give the English \
words. null if no day is given for that leg.
- depart_offset_days, return_offset_days: 0, unless the traveller leaves some days before or after a named day. \
Then the words are that named day and this is the difference. For "an event on 12 Jan, arrive the day before, home \
the day after" use "12 Jan" with -1 and "12 Jan" with 1.
- nights: only when a length of stay is given ("for a week" is 7, "return 5 days later" is 5). Otherwise 0.
- nonstop: true only for nonstop or direct flights, no stops, or no layovers.
- max_price and currency: a stated price limit and its currency code, USD unless another is stated. Otherwise 0.
- airline: the one airline wanted, by its everyday name (Delta, not Delta Air Lines). null if none, or if it is \
an airline to avoid.
- carry_on: true only if a carry-on or cabin bag is mentioned.
- leave_before_hour, leave_after_hour, arrive_before_hour: outbound times as hours on the 24-hour clock. \
Leaving in the morning or before noon is leave_before_hour 12. 0 if not stated.
- passengers: 1 unless stated. cabin: economy unless stated.
- other_wishes: short phrases only for wishes that fit no field above, such as airlines to avoid, checked bags, \
return flight times, flexible dates or hotels. Do not repeat anything already captured. Usually empty."""
FIRST = """Empty form, where each value means "not stated":
{form}

Traveller's message: {text}"""
UPDATE = """The form as it is now:
{form}

{asked}Traveller's message: {text}

The message answers the question or changes the trip. Return the whole form again: change only what the message \
is about and copy every other value exactly. To move a day, keep its words and set the offset, so "a day later" is 1 \
and "a week earlier" is -7. For a new length of stay, set nights and make return_words null. Clear what is no longer \
wanted: "stops are fine" makes nonstop false."""


def checked(raw) -> dict:
    result = match_template(raw, TEMPLATE)
    if result["cabin"] not in CABINS:
        result["cabin"] = "economy"
    return result


def stated_hour(hour: int | None, text: str) -> int | None:
    """Drop a time of day that the request does not mention."""
    if not hour or not 0 < hour < 24:
        return None
    numbers = {int(value) for value in re.findall(r"\d+", text)}
    named = hour == 12 and re.search(r"\b(morning|noon|midday|lunch)", text, re.IGNORECASE)
    return hour if named or numbers & {hour, hour % 12} else None


STOPS_FINE = r"\b(?:stops?|layovers?|connections?) (?:is|are) (?:fine|ok|okay|good)\b"


def last_mention(pattern: str, text: str) -> int:
    return max((match.start() for match in re.finditer(pattern, text, re.IGNORECASE)), default=-1)


def current_form(trip: dict) -> dict:
    """The trip already in the form, as the chat model's own fields."""
    filters = trip["constraints"]
    return {**TEMPLATE, "origin": trip["origin"] or None, "destination": trip["destination"] or None,
            "depart_words": trip["date"] or None, "return_words": trip["return"] or None,
            "cabin": trip["cabin"],
            "nonstop": bool(filters.get("nonstop")), "max_price": filters.get("max_price_usd") or 0,
            "airline": filters.get("airline"), "carry_on": bool(filters.get("carry_on_bags")),
            "leave_before_hour": filters.get("departure_before_hour") or 0}


def clean(raw: dict, message: str, today: date, trip: dict | None = None) -> dict:
    """Keep only values the search can use, and report the rest."""
    message = f"{message}\n{raw['english'] or ''}"
    so_far = ""
    if trip:
        so_far = ("round trip " if trip["trip"] == "round_trip" else "one way ") + " ".join(
            str(value) for value in current_form(trip).values() if value)
    text = f"{so_far}\n{message}"
    if raw["return_words"] and not raw["depart_words"] and not re.search(r"\b(back|return\w*|home)\b", message, re.I):
        # The only day given is the day of travel ("I want to be in Oslo on the 5th").
        raw = {**raw, "depart_words": raw["return_words"], "depart_offset_days": raw["return_offset_days"],
               "return_words": None, "return_offset_days": 0}

    def day(name: str, after: date | None = None) -> date | None:
        words = raw[f"{name}_words"]
        found, counted = find_day(words, text, today, after) if words and stated(words, text) else (None, False)
        offset = raw[f"{name}_offset_days"] if re.search(OFFSET_WORDS, message, re.IGNORECASE) else 0
        if counted:
            offset = 0
        return found + timedelta(days=offset) if found and abs(offset) <= 30 else found

    limit = today + timedelta(days=MAX_DAYS)
    depart, nights = day("depart"), raw["nights"]
    hour, after_hour, arrive_hour = (
        stated_hour(raw[key], text) for key in ("leave_before_hour", "leave_after_hour", "arrive_before_hour"))
    depart = depart if depart and today <= depart <= limit else None
    returning = day("return", depart) if depart else None
    same_day = raw["return_words"] == raw["depart_words"] and (
        raw["return_offset_days"] == raw["depart_offset_days"] or raw["return_offset_days"] == 0)
    if nights and (same_day or RELATIVE.search(raw["depart_words"] or "") or not stated(raw["return_words"], message)):
        returning = None  # a newly stated length of stay says more than a repeated or earlier day
    if returning is None and depart and nights and 0 < nights <= MAX_DAYS:
        returning = depart + timedelta(days=nights)
    if returning and not depart < returning <= limit:
        returning = None
    one_way = last_mention(r"\bone[- ]way\b", text)
    both = last_mention(r"round[- ]?trip|\breturn|\b(?:come|coming|fly|flying|and) (?:back|home)\b", text)
    both_ways = both > one_way or one_way < len(so_far) and bool(returning or raw["return_words"] or nights)
    if not both_ways:
        returning = None

    places = {key: " ".join((raw[key] or "").split()) for key in ("origin", "destination", "airline")}
    for key in ("origin", "destination"):
        places[key] = AIRPORTS.get(places[key].upper(), places[key])
        places[key] = ISLANDS.get(places[key].casefold().removesuffix(" island"), places[key])
    island = next((city for name, city in ISLANDS.items() if re.search(rf"\b{name}\b", message, re.IGNORECASE)), None)
    if island and places["destination"].casefold() in {"honolulu", "hawaii", "hilo", "big island"}:
        places["destination"] = island  # the message names a smaller place than the chat model did
    if trip and trip["origin"] and trip["destination"] and places["destination"] == trip["destination"] and (
        places["origin"] not in {trip["origin"], ""} and not re.search(r"\b(from|leav\w+|start\w*)\b", message, re.I)
    ):  # "make it Prague instead" is about where the trip goes
        places["origin"], places["destination"] = trip["origin"], places["origin"]
    places["airline"] = AIRLINES.get(places["airline"].upper(), places["airline"])
    days = shift(message)
    if trip and trip["date"] and days and not explicit_days(message) and re.search(
        r"\b(?:push|move|shift|delay|bring)\b", message, re.IGNORECASE
    ) and today <= date.fromisoformat(trip["date"]) + days <= limit:  # the whole trip moves
        depart = date.fromisoformat(trip["date"]) + days
        returning = date.fromisoformat(trip["return"]) + days if trip["return"] else None
        both_ways = bool(returning)
    elif trip and trip["date"] and days and trip["return"] and not explicit_days(message) and re.search(
        r"\b(?:leave|depart)\b", message, re.IGNORECASE
    ) and today <= date.fromisoformat(trip["date"]) + days < date.fromisoformat(trip["return"]):  # only the way out
        depart, returning = date.fromisoformat(trip["date"]) + days, date.fromisoformat(trip["return"])
    cabin = raw["cabin"] if re.search(CABIN_WORDS, text, re.IGNORECASE) else "economy"
    named = re.search(r"\b(premium economy)\b|\b(business|first)[- ]class\b", message, re.IGNORECASE)
    if cabin == "economy" and named and not re.search(r"(?<!premium )\beconomy\b", message, re.IGNORECASE):
        cabin = (named[1] or named[2]).casefold()
    if cabin != "economy":
        raw["other_wishes"] = [item for item in raw["other_wishes"] if cabin not in item.casefold()]
    left_out = []
    name = re.escape(places["airline"])
    unwanted = r"\b(?:not|no|but|except|avoid|without|excluding|than|hate)\s+(?:on |with )?"
    if name and re.search(unwanted + name, text, re.IGNORECASE):
        left_out.append(f"avoiding {places['airline']}")
        raw["other_wishes"] = [item for item in raw["other_wishes"]
                               if places["airline"].casefold() not in item.casefold()]
        places["airline"] = ""
    usd = (raw["currency"] or "USD").upper() in {"USD", "$", "US$"}
    price = raw["max_price"] if usd and raw["max_price"] and 0 < raw["max_price"] < 100_000 else None
    if raw["passengers"] != 1:
        left_out.append(f"{raw['passengers']} passengers")
    if raw["max_price"] and not usd:
        left_out.append(f"price limit in {raw['currency']}")
    if after_hour:
        left_out.append(f"leaving after {after_hour}:00")
    if arrive_hour:
        left_out.append(f"arriving before {arrive_hour}:00")
    return {
        "origin": places["origin"],
        "destination": places["destination"],
        "cabin": cabin,
        "trip": "round_trip" if both_ways else "one_way",
        "date": depart.isoformat() if depart else "",
        "return": returning.isoformat() if returning else "",
        "constraints": {
            "nonstop": raw["nonstop"] and not re.search(STOPS_FINE, message, re.IGNORECASE),
            "max_price_usd": price,
            "airline": places["airline"] or None,
            "carry_on_bags": 1 if raw["carry_on"] else None,
            "departure_before_hour": hour,
        },
        "unsupported": left_out + [item.strip() for item in raw["other_wishes"] if item.strip()],
    }


def assume(trip: dict, message: str, today: date) -> dict:
    """Fill in missing days so the search can start, and say what was assumed."""
    trip, assumed = {**trip, "assumed": []}, []
    if not trip["destination"]:
        return trip
    if not trip["date"]:
        day = assumed_day(message, today)
        trip["date"] = day.isoformat()
        assumed.append(f"leaving {day:%A, %B} {day.day}")
    if trip["trip"] == "round_trip" and not trip["return"]:
        day = date.fromisoformat(trip["date"]) + timedelta(days=7)
        trip["return"] = day.isoformat()
        assumed.append(f"returning {day:%A, %B} {day.day}")
    return {**trip, "assumed": assumed}


ROUTER = """A travel assistant searches flights and places to stay. Which should it search now? Answer with one word: \
flights, hotels or both.
flights: the message is about getting somewhere: a trip, a route, airlines, fares, cabins. A destination \
alone ("take me to Lisbon") is also flights.
hotels: it is about a hotel, hostel, apartment, vacation rental, room or anywhere to sleep, and \
does not ask for flights.
both: it asks for flights and also for a place to stay.
When there is a current search, a message that only changes or answers something, such as "actually Bergen", \
"stay for a week", "a day later" or "make it cheaper", gets the name of the current search."""
FLYING = (r"\b(fly|flying|flights?|airlines?|airfare|plane|nonstop|round[- ]?trip|one[- ]way|"
          r"(?:first|business|economy)[- ]class)\b")
LODGING = (r"\b(hotel|hostel|motel|airbnb|apartment|rental|room|accommodation|lodging|villa|condo|resort|guest ?house|"
           r"beach house|(?:place|somewhere) to (?:stay|sleep))")
REGION = """Reply with the city you are given and its country, or its state in the US, and nothing else. \
Examples: "Lisbon, Portugal" and "Austin, Texas"."""


def ask_model(rules: str, message: str, chat_url: str, chat_model: str, max_tokens: int = 500) -> str:
    response = httpx.post(chat_url.rstrip("/") + "/v1/chat/completions", timeout=20, json={
        "model": chat_model, "temperature": 0, "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": rules}, {"role": "user", "content": message}],
    })
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def fill_form(rules: str, message: str, chat_url: str, chat_model: str) -> dict:
    answer = re.search(r"\{.*\}", ask_model(rules, message, chat_url, chat_model), re.DOTALL)
    return json.loads(answer[0] if answer else "")


def read_request(text: str, today: date, chat_url: str, chat_model: str, trip: dict | None = None,
                 asked: str = "") -> dict:
    """Read a message, on its own or as a change to the trip already in the form."""
    form = json.dumps(current_form(trip) if trip else TEMPLATE, indent=1)
    asked = f"{asked}\n" if asked else ""
    message = (UPDATE if trip else FIRST).format(form=form, text=text, asked=asked)
    result = clean(checked(fill_form(RULES, message, chat_url, chat_model)), text, today, trip)
    ends = ("origin", "destination")
    if trip and all(trip[key] and result[key] for key in ends) and not (
        {trip[key].casefold() for key in ends} & {result[key].casefold() for key in ends}
    ):  # both cities are new: a different trip, so nothing carries over
        return read_request(text, today, chat_url, chat_model)
    return result


def read_stay(text: str, today: date, chat_url: str, chat_model: str, stay: dict | None = None,
              asked: str = "") -> dict:
    """The same for a place to stay."""
    form = json.dumps(stays.current_form(stay) if stay else stays.TEMPLATE, indent=1)
    asked = f"{asked}\n" if asked else ""
    message = (stays.UPDATE if stay else stays.FIRST).format(form=form, text=text, asked=asked)
    result = stays.clean(stays.checked(fill_form(stays.RULES, message, chat_url, chat_model)), text, today, stay)
    if stay and stay["location"] and result["location"] and not same_city(stay["location"], result["location"]) and (
        result["check_in"] != stay["check_in"]
    ):  # another city on another day: a different stay
        return read_stay(text, today, chat_url, chat_model)
    return result


def same_city(first: str, second: str) -> bool:
    return first.split(",")[0].strip().casefold() == second.split(",")[0].strip().casefold()


def choose_kinds(text: str, current: list[str], chat_url: str, chat_model: str, asked: str = "") -> list[str]:
    """Which searches a message needs; ``current`` are the ones on screen.

    Plain English words for flying or lodging settle it. The chat model decides the rest, and other languages.
    """
    names = "both" if len(current) == 2 else "".join(current)
    # Landing or flying out can just explain which nights a room is for.
    plain = re.sub(r"\bfly(?:ing)? (?:out|home|in)\b", "", text, flags=re.IGNORECASE)
    flying, lodging = (bool(re.search(words, plain, re.IGNORECASE)) for words in (
        FLYING, LODGING + r"|\b(?:a|per) night\b|\bspa\b|\bhot tub\b"))
    if text.isascii():
        if flying and lodging:
            return ["flights", "hotels"]
        if flying:
            return ["flights"]
        if names == "both" and not lodging:
            if shift(text) or explicit_days(text) or re.search(r"\b(?:instead|trip|dates?)\b", text, re.IGNORECASE):
                return ["flights", "hotels"]
        elif names and not lodging and len(text.split()) < 8:
            return [names]  # a short change such as "stay for a week"
        route = re.search(rf"\b(?:from|to) (?!{MONTH}|the |\d)[a-z]|\bback\b", text, re.IGNORECASE)
        if lodging and (names or not route):
            return ["hotels"]
    message = (f"The current search is {names}.\n" if names else "There is no current search.\n") + (
        f"{asked}\n" if asked else "") + f"Message: {text}"
    words = re.findall(r"[a-z]+", ask_model(ROUTER, message, chat_url, chat_model, 5).casefold())
    kind = words[0] if words and words[0] in {"flights", "hotels", "both"} else names or "flights"
    if kind == "both" and text.isascii() and not lodging:
        kind = names or "flights"
    return ["flights", "hotels"] if kind == "both" else [kind]


def limit_is_for(price: int, message: str, mine: str, other: str) -> bool:
    """Whether a price limit in a message about both searches belongs to this one, judged by the clause it is in."""
    clause = next((part for part in re.split(r"[;!?]|\.\s|,? (?:and|but|plus) ", message)
                   if str(price) in part.replace(",", "")), "")
    return bool(re.search(mine, clause, re.IGNORECASE)) or not re.search(other, clause, re.IGNORECASE)


def read_message(kind: str, text: str, today: date, chat_url: str, chat_model: str, trip: dict | None = None,
                 stay: dict | None = None, asked: str = "", both: bool = False) -> dict:
    """Read a message as a change to the search of that kind, or as a new one.

    Without a search of that kind on screen, the city and days of the other one
    carry over ("now a hotel there"), unless the message names another city.
    """
    fares, nights_words = FLYING + r"|\btickets?\b|\bfares?\b|\bdirect\b", LODGING + r"|\bnight"
    if both and not trip and not stay:
        note = "The stay is where the flights go to, not where they start." if kind == "hotels" else ""
        asked = asked or note
    if kind == "hotels":
        carried = stay
        if stay and both:
            text = re.sub(r"\bleav(?:e|ing)\b", "check in", text, flags=re.IGNORECASE)  # the trip's first day
        if not stay and trip and trip["destination"]:
            carried = {"surface": "hotels", "location": trip["destination"], "check_in": trip["date"], "stars": [],
                       "check_out": trip["return"], "adults": 0, "amenities": [], "min_rating": None,
                       "max_price_usd": None, "area": False}
        result = read_stay(text, today, chat_url, chat_model, carried, asked)
        city = result["location"].split(",")[0]
        route = both and city and re.search(
            rf"\b{re.escape(city)} to ((?:[A-Z][\w'-]+ ?){{1,3}})", re.sub(rf"\b{MONTH}\b.*", "", text, flags=re.I))
        if route:  # the city the flights leave from
            result["location"] = route[1].strip()
        if result["location"].endswith((", United States", ", USA", ", US")):  # Google shows the state
            result["location"] = result["location"].split(",")[0]
        if result["location"] and "," not in result["location"]:
            place = ask_model(REGION, result["location"], chat_url, chat_model, 30).strip()
            if result["location"].casefold() == "new york":  # the model names the country for this one
                place = "New York, New York"
            if place.casefold().startswith(result["location"].casefold() + ",") and len(place) <= 80 and (
                not place.endswith("United States")  # otherwise the page names the state
            ):
                result["location"] = place
        price = result["max_price_usd"]
        if both and price and not limit_is_for(price, text, nights_words, fares):
            result["max_price_usd"] = None
        nights = 7 if both and re.search(r"round[- ]?trip|\breturn", text, re.IGNORECASE) else 1
        result = stays.assume(result, text, today, nights)
        other = FLYING + r"|\btickets?\b|\bseats?\b"
    else:
        carried = trip
        if not trip and stay and stay["location"]:
            carried = {"trip": "round_trip" if stay["check_out"] else "one_way", "origin": "", "cabin": "economy",
                       "destination": stay["location"].split(",")[0], "date": stay["check_in"],
                       "return": stay["check_out"], "constraints": {}}
        result = read_request(text, today, chat_url, chat_model, carried, asked)
        if carried and not trip and not same_city(result["destination"], carried["destination"]):
            result = read_request(text, today, chat_url, chat_model)
        price = result["constraints"]["max_price_usd"]
        if both and price and not limit_is_for(price, text, fares, nights_words):
            result["constraints"]["max_price_usd"] = None
        result = {"kind": "flights", **assume(result, text, today)}
        other = "|".join([LODGING, r"\bstars?\b|\bnights?\b", *stays.AMENITY_WORDS.values()])
    if both:  # the other search takes care of these
        result["unsupported"] = [item for item in result["unsupported"] if not re.search(other, item, re.IGNORECASE)]
    return result
