"""Turn a free-form request into trip fields for the person to check.

A small chat model reads the wording; this code does the date arithmetic and
drops anything invalid. Nothing here chooses a browser action.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import httpx

MAX_DAYS = 330
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
COUNTS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "fourteen": 14}
ORDINALS = {"first": "1st", "second": "2nd", "third": "3rd"}
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
FOREIGN_MONTHS = (
    "enero janvier januar gennaio janeiro", "febrero février fevrier februar febbraio fevereiro",
    "marzo mars märz marz março marco", "abril avril aprile", "mayo mai maggio maio", "junio juin juni giugno junho",
    "julio juillet juli luglio julho", "agosto août aout", "septiembre septembre settembre setembro",
    "octubre octobre oktober ottobre outubro", "noviembre novembre novembro", "diciembre décembre decembre dezember "
    "dicembre dezembro",
)
ENGLISH_MONTH = {word: MONTHS[index] for index, words in enumerate(FOREIGN_MONTHS) for word in words.split()}
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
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
another language. Reply with one JSON object only, with every key of the form you are given.
- english: the message translated to English when it is in another language, otherwise null.
- origin, destination: English city names as Google Flights spells them (NYC and JFK are New York, SF is \
San Francisco, LAX is Los Angeles). If several places are offered, use the first. Someone who lives or is in a city \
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


def resolve_day(words, today: date, after: date | None = None) -> date | None:
    """The day some words mean, or None when they do not name one day.

    ``after`` is the departure, so "back Sunday" is the Sunday following it.
    "Next Friday" is read as the Friday of next week; the person confirms it.
    """
    text = " ".join(str(words or "").casefold().replace(",", " ").split())
    start = after or today
    text = re.sub(r"[^\W\d_]+", lambda match: ENGLISH_MONTH.get(match[0], match[0]), text)
    text = re.sub(r"(?<=\d)(?:\.? de|\.) (?=[a-z])", " ", text)
    text = re.sub(r"\b(first|second|third)(?= of)", lambda match: ORDINALS[match[1]], text)
    try:
        if match := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
            return date(*map(int, match.groups()))
        first = re.search(rf"\b{MONTH}\s+{DAY}\b(?:\s+(\d{{4}}))?", text)
        second = re.search(rf"\b{DAY}\s+(?:of\s+)?{MONTH}(?:\s+(\d{{4}}))?", text)
        if first or second:
            month, day, year = first.groups() if first else (second[2], second[1], second[3])
            month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month))
            if year:
                return date(int(year), month, int(day))
            found = date(start.year, month, int(day))
            return found if found >= start else date(start.year + 1, month, int(day))
        if match := re.fullmatch(r"(?:on )?(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}|\d{2}))?", text):
            month, day, year = (int(value) if value else None for value in match.groups())
            if month > 12:  # US order, unless only the other one is possible
                month, day = day, month
            if year:
                return date(year + 2000 if year < 100 else year, month, day)
            found = date(start.year, month, day)
            return found if found >= start else date(start.year + 1, month, day)
        if match := re.fullmatch(r"(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)", text):
            found = date(start.year, start.month, int(match[1]))
            if found < start:
                year, month = divmod(start.year * 12 + start.month, 12)
                found = date(year, month + 1, int(match[1]))
            return found
    except ValueError:
        return None
    if match := re.search(r"\b(?:in )?(\d+|[a-z]+) (day|week)s?\b(?! (?:before|after|early|earlier))", text):
        count = int(match[1]) if match[1].isdigit() else COUNTS.get(match[1])
        if count:  # "in two weeks" counts from today, "ten days later" from the departure
            return start + timedelta(days=count * (7 if match[2] == "week" else 1))
    if "day after tomorrow" in text:
        return today + timedelta(days=2)
    if "tomorrow" in text:
        return today + timedelta(days=1)
    if re.search(r"\b(today|tonight)\b", text):
        return today
    monday = today - timedelta(days=today.weekday())
    if "weekend" in text:
        day = monday + timedelta(days=(7 if "next" in text else 0) + (4 if after is None else 6))
        return day if day >= today else None
    for index, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name[:3]}(?:{name[3:]})?\b", text):
            if "next" in text:
                return monday + timedelta(days=7 + index)
            return start + timedelta(days=(index - start.weekday()) % 7 or 7)
    return None


def checked(raw) -> dict:
    """Replace missing or wrongly typed values with "not stated"."""
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object")
    result = {}
    for key, default in TEMPLATE.items():
        value = raw.get(key)
        kind = str if default is None else type(default)
        limit = 1000 if key == "english" else 80
        result[key] = value if type(value) is kind and (kind is not str or len(value) <= limit) else default
    result["other_wishes"] = [item[:60] for item in result["other_wishes"][:4] if isinstance(item, str)]
    if result["cabin"] not in CABINS:
        result["cabin"] = "economy"
    return result


RELATIVE = re.compile(r"\b(?:(\d+|[a-z]+) )?days? (before|early|earlier|after|later)\b")


def explicit_days(text: str) -> list[str]:
    """Dates written out with a month, such as "March 20" or "12 Jan"."""
    return [match[0] for match in re.finditer(rf"\b{MONTH}\s+{DAY}\b(?:,?\s+\d{{4}})?|\b{DAY}\s+(?:of\s+)?{MONTH}",
                                              text.casefold())]


def find_day(words, text: str, today: date, after: date | None = None) -> tuple[date | None, bool]:
    """Resolve quoted words with the message around them; also say whether they already include an offset."""
    quoted = " ".join(str(words or "").casefold().split())
    if relative := RELATIVE.search(quoted):  # "the day before" some event with the message's only full date
        days = explicit_days(text)
        count = {"the": 1, None: 1, **COUNTS}.get(relative[1]) or (relative[1].isdigit() and int(relative[1]))
        if len(set(days)) == 1 and count and relative[2] != "later":
            return resolve_day(days[0], today) + timedelta(
                days=count if relative[2] == "after" else -count), True
    if number := re.fullmatch(r"(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)", quoted):  # its month may be elsewhere
        full = [item for item in explicit_days(text) if number[1] in re.findall(r"\d+", item)]
        if full:
            return resolve_day(full[0], today, after), False
    return resolve_day(words, today, after), bool(re.search(r"\b(in|later|from)\b|tomorrow", quoted))


def stated(words, text: str) -> bool:
    """The model must quote the request; every number and word has to appear in it."""
    source = re.findall(r"\d+|[a-z]+", text.casefold())
    return all(any(item.startswith(token[:3]) if token.isalpha() else item == token for item in source)
               for token in re.findall(r"\d+|[a-z]+", str(words or "").casefold())
               if token not in {"st", "nd", "rd", "th", "the", "on", "of", "in"})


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
        offset = raw[f"{name}_offset_days"]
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
    if raw["cabin"] != "economy":
        left_out.append(f"{raw['cabin']} class")
    if raw["max_price"] and not usd:
        left_out.append(f"price limit in {raw['currency']}")
    if after_hour:
        left_out.append(f"leaving after {after_hour}:00")
    if arrive_hour:
        left_out.append(f"arriving before {arrive_hour}:00")
    return {
        "origin": places["origin"],
        "destination": places["destination"],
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
        names = "|".join(f"{name}|{name[:3]}" for name in MONTHS)
        month = re.search(rf"\b(?:in|during|early|mid|late|of|next|around)[ -]({names})\b", message, re.IGNORECASE)
        day = today + timedelta(days=14)
        if month:
            index = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month[1].casefold()[:3]))
            middle = date(today.year, index, 15)
            if index == today.month:
                day = max(middle, today + timedelta(days=1))
            else:
                day = middle if middle > today else date(today.year + 1, index, 15)
        if day > today + timedelta(days=MAX_DAYS):
            day = today + timedelta(days=14)
        trip["date"] = day.isoformat()
        assumed.append(f"leaving {day:%A, %B} {day.day}")
    if trip["trip"] == "round_trip" and not trip["return"]:
        day = date.fromisoformat(trip["date"]) + timedelta(days=7)
        trip["return"] = day.isoformat()
        assumed.append(f"returning {day:%A, %B} {day.day}")
    return {**trip, "assumed": assumed}


def read_request(text: str, today: date, chat_url: str, chat_model: str, trip: dict | None = None,
                 asked: str = "") -> dict:
    """Read a message, on its own or as a change to the trip already in the form."""
    form = json.dumps(current_form(trip) if trip else TEMPLATE, indent=1)
    asked = f"The form asked: {asked}\n" if asked else ""
    message = (UPDATE if trip else FIRST).format(form=form, text=text, asked=asked)
    try:
        response = httpx.post(chat_url.rstrip("/") + "/v1/chat/completions", timeout=20, json={
            "model": chat_model, "temperature": 0, "max_tokens": 500,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": RULES},
                         {"role": "user", "content": message}],
        })
        response.raise_for_status()
        answer = re.search(r"\{.*\}", response.json()["choices"][0]["message"]["content"], re.DOTALL)
        result = clean(checked(json.loads(answer[0] if answer else "")), text, today, trip)
        ends = ("origin", "destination")
        if trip and all(trip[key] and result[key] for key in ends) and not (
            {trip[key].casefold() for key in ends} & {result[key].casefold() for key in ends}
        ):  # both cities are new: a different trip, so nothing carries over
            return read_request(text, today, chat_url, chat_model)
        return result
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
        raise RuntimeError("Could not read that request. Fill in the trip below instead.") from exc
