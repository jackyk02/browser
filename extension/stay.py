"""Turn a free-form request for a place to stay into search fields.

Like request.py: a small chat model reads the wording, code works out the days
and drops what the message does not say.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta

from .hotels import AMENITIES, MAX_ADULTS, RATINGS
from .wording import (
    MAX_DAYS,
    NUMBER,
    OFFSET_WORDS,
    RELATIVE,
    assumed_day,
    count,
    explicit_days,
    find_day,
    match_template,
    shift,
    stated,
)

TEMPLATE = {
    "english": None, "location": None, "area": False, "rental": False, "check_in_words": None,
    "check_in_offset_days": 0,
    "check_out_words": None, "check_out_offset_days": 0, "nights": 0, "adults": 0, "children": 0, "min_rating": 0.0,
    "amenities": [], "max_price_per_night": 0, "currency": "USD", "other_wishes": [],
}
RULES = f"""You fill in a hotel search form from what a traveller writes. The wording may be casual, misspelled or in \
another language. It may ask for flights too: use only what concerns the stay, and then the stay runs from the day \
of arrival to the day of return. Reply with one JSON object only, with every key of the form you are given.
- english: the message translated to English when it is in another language, otherwise null.
- location: the city to stay in, in English, with its country, or its state in the US: "Lisbon, Portugal", \
"Austin, Texas". For a landmark or district, give its city. Keep an island or region as it is called: \
"Big Island, Hawaii", "Tuscany, Italy". If several places are offered, use the first. null if \
not stated; never guess. It is never the traveller's home.
- area: true if that location is an island or region instead of a city.
- rental: true only for a vacation rental, apartment, holiday home, house, villa or Airbnb. Otherwise false.
- check_in_words, check_out_words: copy the words that give the day; do not work out the date. \
Examples: "Jan 14", "3/12", "next Friday", "tomorrow", "in two weeks", "the 15th", "next weekend". For "Feb 12-16" \
use "Feb 12" and "Feb 16". For a weekend use the weekend words in both. In another language, give the English words. \
null if that day is not given.
- check_in_offset_days, check_out_offset_days: 0, unless the traveller arrives or leaves some days before or after a \
named day. Then the words are that named day and this is the difference.
- nights: only when a length of stay is given ("for a week" is 7, "three nights" is 3). Otherwise 0.
- adults: how many adults will stay, counting the traveller: "me and my wife" is 2, "just me" is 1, \
"me, my husband and two kids" is 2 with 2 children. 0 if not stated.
- children: how many children. 0 if none are mentioned.
- min_rating: the lowest guest review score wanted, out of 5: "well reviewed" is 4.0. 0 if not stated. \
A "4-star hotel" is a hotel class, not a review score: put it in other_wishes.
- amenities: only ones the traveller asks for, spelled as in this list: {", ".join(AMENITIES)}. Usually empty.
- max_price_per_night and currency: a stated price limit for one night and its currency code, USD unless another is \
stated. Otherwise 0.
- other_wishes: short phrases only for wishes that fit no field above, such as a landmark to be near, a hotel class, a \
brand, a total budget, a number of rooms or free cancellation. Do not repeat anything already captured. \
Usually empty."""
FIRST = """Empty form, where each value means "not stated":
{form}

Traveller's message: {text}"""
UPDATE = """The form as it is now:
{form}

{asked}Traveller's message: {text}

The message answers the question or changes the stay. Return the whole form again: change only what the message \
is about and copy every other value exactly. To move a day, keep its words and set the offset, so "a day later" is 1 \
and "a week earlier" is -7. For a new length of stay, set nights and make check_out_words null. Clear what is no \
longer wanted, and keep amenities that are not mentioned."""
# Words that show an amenity was asked for, checked against the message.
AMENITY_WORDS = {
    "Free Wi-Fi": r"wi-?fi|internet", "Pool": r"pool|swim", "Indoor pool": r"indoor", "Outdoor pool": r"outdoor",
    "Hot tub": r"tub|jacuzzi|whirlpool", "Spa": r"\bspa\b", "Fitness center": r"gym|fitness|work ?out",
    "Free breakfast": r"breakfast", "Breakfast": r"breakfast", "Free parking": r"park", "Parking": r"park",
    "Kitchen": r"kitchen|cook", "Pet-friendly": r"\bpets?\b|dog|cat\b|puppy", "Kid-friendly": r"kid|child|famil",
    "Air-conditioned": r"\bair[- ]?con|\bac\b|a/c", "Restaurant": r"restaurant", "Bar": r"\bbar\b",
    "Room service": r"room service",
    "Beach access": r"beach", "Wheelchair accessible": r"wheelchair|accessib", "EV charger": r"\bev\b|charg|electric",
    "Patio or deck": r"patio|deck|terrace", "Outdoor grill": r"grill|bbq|barbecue",
}

ALONE = (r"\b(?:just|only|for) me\b|\bmyself\b|\balone\b|\bsolo\b|\bsingle\b|\bfor one\b(?! night)|"
         r"\b(?:1|one) (?:adult|person|guest|traveler|traveller)\b")


def hotel_class(message: str) -> list[int]:
    """The classes asked for: "5 star", "4 or 5 star", "at least 4 stars"."""
    words = "one|two|three|four|five"
    match = re.search(rf"\b(?:([1-5]|{words})(?:[- ]?stars?)? (?:or|to|and) )?([1-5]|{words})[- ]?stars?\b( (?:or|and) "
                      r"(?:better|higher|above|up|more))?", message, re.IGNORECASE)
    before = message[:match.start()] if match else ""
    if not match or re.search(r"(?:rated|rating|review\w*|score)\W+(?:\w+\W+){0,3}$", before, re.IGNORECASE):
        return []
    first, last = (count(item) if item else 0 for item in match.groups()[:2])
    more = match[3] or re.search(r"(?:at least|minimum|min\.?)\s*(?:a\s*)?$", before, re.IGNORECASE)
    return list(range(min(first or last, last), (5 if more else last) + 1))


RENTAL = r"\b(?:apartment|airbnb|villa|condo|(?:vacation|holiday) (?:rental|home|house)|beach house|cottage|cabin)s?\b"
AREAS = {"big island", "maui", "kauai", "oahu", "bali", "tuscany"}
# Google's spelling, where the chat model tends to use another.
COUNTRIES = {"Czech Republic": "Czechia", "Turkey": "Türkiye", "Holland": "Netherlands", "UK": "United Kingdom",
             "UAE": "United Arab Emirates"}


def named_place(location: str) -> str:
    city, comma, region = " ".join(location.split()).partition(", ")
    return f"{city}{comma}{COUNTRIES.get(region, region)}"


def checked(raw) -> dict:
    result = match_template(raw, TEMPLATE)
    result["amenities"] = [item for item in dict.fromkeys(
        value for value in result["amenities"] if isinstance(value, str)) if item in AMENITIES]
    return result


def current_form(stay: dict) -> dict:
    return {**TEMPLATE, "location": stay["location"] or None, "rental": stay["surface"] == "vacation_rentals",
            "check_in_words": stay["check_in"] or None, "check_out_words": stay["check_out"] or None,
            "adults": stay["adults"], "min_rating": stay["min_rating"] or 0.0, "amenities": stay["amenities"],
            "max_price_per_night": stay["max_price_usd"] or 0, "area": stay["area"]}


def moved(stay: dict, message: str) -> tuple[date, date] | None:
    """The stay after "a day later", "one night less" or similar, or None if the message is not about that."""
    if not stay["check_in"] or not stay["check_out"] or explicit_days(message):
        return None
    arrive, leave = date.fromisoformat(stay["check_in"]), date.fromisoformat(stay["check_out"])
    text = message.casefold()
    longer = re.search(rf"\b{NUMBER} (?:nights?|days?) (longer|more|extra|less|fewer|shorter)\b", text)
    extra = re.search(rf"\b{NUMBER} (extra|more|additional|fewer|less) (?:nights?|days?)\b", text)
    if match := longer or extra:
        nights = count(match[1]) * (-1 if match[2] in {"less", "fewer", "shorter"} else 1)
        return (arrive, leave + timedelta(days=nights)) if arrive < leave + timedelta(days=nights) else None
    if days := shift(text):
        ends = bool(re.search(r"\b(check(?:ing)?[- ]?out|leav\w+|until)\b", text))
        starts = bool(re.search(r"\b(check(?:ing)?[- ]?in|arriv\w+)\b", text))
        result = (arrive if ends and not starts else arrive + days, leave if starts and not ends else leave + days)
        return result if result[0] < result[1] else None
    return None


def clean(raw: dict, message: str, today: date, stay: dict | None = None) -> dict:
    """Keep only values the search can use, and report the rest."""
    message = f"{message}\n{raw['english'] or ''}"
    text = message
    if stay:
        text = " ".join(str(value) for value in current_form(stay).values() if value) + "\n" + message
    if raw["check_out_words"] and not raw["check_in_words"] and not re.search(r"\b(until|till|check ?out|leav)", text):
        raw = {**raw, "check_in_words": raw["check_out_words"], "check_in_offset_days": raw["check_out_offset_days"],
               "check_out_words": None, "check_out_offset_days": 0}

    def day(name: str, after: date | None = None) -> date | None:
        words = raw[f"{name}_words"]
        found, counted = find_day(words, text, today, after) if words and stated(words, text) else (None, False)
        offset = raw[f"{name}_offset_days"] if not counted and re.search(OFFSET_WORDS, message, re.I) else 0
        return found + timedelta(days=offset) if found and abs(offset) <= 30 else found

    limit = today + timedelta(days=MAX_DAYS)
    arrive, nights = day("check_in"), raw["nights"]
    arrive = arrive if arrive and today <= arrive <= limit else None
    leave = day("check_out", arrive) if arrive else None
    same = raw["check_in_words"] == raw["check_out_words"] and (
        raw["check_in_offset_days"] == raw["check_out_offset_days"] or raw["check_out_offset_days"] == 0)
    if nights and (same or RELATIVE.search(raw["check_in_words"] or "") or not stated(raw["check_out_words"], message)):
        leave = None  # a newly stated length of stay says more than a repeated or earlier day
    if stay and not nights and arrive and stay["check_in"] and stay["check_out"] and (
        arrive.isoformat() != stay["check_in"] and leave and leave.isoformat() == stay["check_out"]
    ) and not re.search(r"\b(until|till|check(?:ing)?[- ]?out|same)\b", message, re.IGNORECASE):
        # Moving the arrival moves the whole stay.
        leave = arrive + (date.fromisoformat(stay["check_out"]) - date.fromisoformat(stay["check_in"]))
    if nights and re.search(r"\bnights?\b", message, re.IGNORECASE):
        leave = None  # "a hotel for the first three nights" of a longer trip
    if leave is None and arrive and 0 < nights <= 60:
        leave = arrive + timedelta(days=nights)
    if leave and not arrive < leave <= limit + timedelta(days=60):
        leave = None

    if stay and (change := moved(stay, message)) and today <= change[0] <= limit:
        arrive, leave = change

    left_out = []
    adults = raw["adults"] if 0 < raw["adults"] <= MAX_ADULTS else 0
    if adults == 1 and not (stay and stay["adults"] == 1) and not re.search(ALONE, message, re.IGNORECASE):
        adults = 0
    if raw["adults"] > MAX_ADULTS:
        left_out.append(f"{raw['adults']} adults")
    if raw["children"] > 0:
        left_out.append("1 child" if raw["children"] == 1 else f"{raw['children']} children")
    usd = (raw["currency"] or "USD").upper() in {"USD", "$", "US$"}
    price = math.floor(raw["max_price_per_night"])
    if price and not usd:
        left_out.append(f"price limit in {raw['currency']}")
    stars = hotel_class(message)
    if not stars and stay and not re.search(r"\bany (?:hotel )?(?:class|stars?)\b", message, re.IGNORECASE):
        stars = stay["stars"]
    wishes = [item.strip() for item in raw["other_wishes"] if item.strip()]
    score = raw["min_rating"]
    if hotel_class(message):  # "5-star hotel" is a class, not a review score
        wishes = [item for item in wishes if not re.search(r"\bstars?\b", item, re.IGNORECASE)]
        if score and not re.search(r"rat(?:ed|ing)|review|score", message, re.IGNORECASE):
            score = stay["min_rating"] or 0 if stay else 0
    praised = r"\b(?:well|highly)[- ](?:reviewed|rated)|\b(?:good|great) (?:reviews|ratings?)"
    if re.search(praised, message, re.IGNORECASE):
        score = score if re.search(r"\d\.\d", message) else 4.0
        wishes = [item for item in wishes if not re.search(praised, item, re.IGNORECASE)]
    rating = next((value for value in RATINGS if value >= score), None) if score > 0 else None
    # The chat model sometimes files an amenity, or what a field already holds, under other wishes.
    for item in wishes[:]:
        named = [name for name, words in AMENITY_WORDS.items() if re.search(words, item, re.IGNORECASE)]
        if named and not re.match(r"(?:no|not|without|avoid)\b", item, re.IGNORECASE):
            raw["amenities"] = [*raw["amenities"], *named[:1]]
            wishes.remove(item)
        elif re.search(ALONE + r"|\bany (?:hotel )?(?:class|stars?)\b", item, re.IGNORECASE):
            wishes.remove(item)
    # An amenity stays until the message mentions it again, and a new one has to be mentioned.
    before = stay["amenities"] if stay else []
    asked = [item for item in AMENITIES if item in (
        raw["amenities"] if re.search(AMENITY_WORDS[item], message, re.IGNORECASE) else before)]
    for plain, specific in (("Pool", ("Indoor pool", "Outdoor pool")), ("Parking", ("Free parking",)),
                            ("Breakfast", ("Free breakfast",))):
        if plain in asked and any(item in asked for item in specific):
            asked.remove(plain)
    place = named_place(raw["location"] or "")
    rental = raw["rental"] or bool(re.search(RENTAL, message, re.IGNORECASE)) and not re.search(
        r"\bhotel", message, re.IGNORECASE)
    return {
        "kind": "hotels", "surface": "vacation_rentals" if rental else "hotels",
        "location": place, "area": raw["area"] or place.split(",")[0].casefold() in AREAS,
        "check_in": arrive.isoformat() if arrive else "", "check_out": leave.isoformat() if leave else "",
        "adults": adults, "stars": stars, "amenities": asked, "min_rating": rating,
        "max_price_usd": price if usd and 0 < price < 100_000 else None,
        "unsupported": left_out + wishes,
    }


def assume(stay: dict, message: str, today: date, nights: int = 1) -> dict:
    """Fill in what is missing so the search can start, and say what was assumed."""
    stay, assumed = {**stay, "assumed": []}, []
    if not stay["location"]:
        return stay
    if not stay["check_in"]:
        day = assumed_day(message, today)
        stay["check_in"], stay["check_out"] = day.isoformat(), ""
        assumed.append(f"checking in {day:%A, %B} {day.day}")
    if not stay["check_out"]:
        stay["check_out"] = (date.fromisoformat(stay["check_in"]) + timedelta(days=nights)).isoformat()
        assumed.append("staying one night" if nights == 1 else f"staying {nights} nights")
    if not stay["adults"]:
        stay["adults"] = 2
        assumed.append("2 adults")
    return {**stay, "assumed": assumed}
