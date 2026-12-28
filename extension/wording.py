"""Days and quotes in a traveller's own words, shared by flight and hotel requests."""

from __future__ import annotations

import re
from datetime import date, timedelta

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


def match_template(raw, template: dict) -> dict:
    """Replace missing or wrongly typed values with "not stated"."""
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object")
    result = {}
    for key, default in template.items():
        value = raw.get(key)
        kind = str if default is None else type(default)
        if type(value) is int and kind is float:
            value = float(value)
        limit = 1000 if key == "english" else 80
        result[key] = value if type(value) is kind and (kind is not str or len(value) <= limit) else default
    result["other_wishes"] = [item[:60] for item in result["other_wishes"][:4] if isinstance(item, str)]
    return result


OFFSET_WORDS = r"\b(?:before|after|earl\w+|later?|prior|ahead|previous|following|push|move|shift|delay|bring|ends?)\b"
RELATIVE = re.compile(r"\b(?:(\d+|[a-z]+) )?(?:days?|evening|night|morning|afternoon) "
                      r"(before|early|earlier|after|later)\b")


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
    if number := re.fullmatch(r"(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)?", quoted):  # its month may be elsewhere
        full = [item for item in explicit_days(text) if number[1] in re.findall(r"\d+", item)]
        if full:
            return resolve_day(full[0], today, after), False
        months = {(day.year, day.month) for item in explicit_days(text) if (day := resolve_day(item, today))}
        if len(months) == 1:  # "March 9 ... on the 8th": the only month in the message
            year, month = months.pop()
            try:
                found = date(year, month, int(number[1]))
            except ValueError:
                found = None
            if found and found >= (after or today):
                return found, False
    return resolve_day(words, today, after), bool(re.search(r"\b(in|later|from)\b|tomorrow", quoted))


def stated(words, text: str) -> bool:
    """The model must quote the request; every number and word has to appear in it."""
    source = re.findall(r"\d+|[a-z]+", text.casefold())
    return all(any(item.startswith(token[:3]) if token.isalpha() else item == token for item in source)
               for token in re.findall(r"\d+|[a-z]+", str(words or "").casefold())
               if token not in {"st", "nd", "rd", "th", "the", "on", "of", "in"})


NUMBER = rf"(\d+|{'|'.join(COUNTS)})"


def count(word: str) -> int:
    return int(word) if word.isdigit() else COUNTS[word.casefold()]


def shift(message: str) -> timedelta | None:
    """How far "a week later", "push it back two days" or "bring it forward a day" moves something."""
    text = message.casefold()
    amount = rf"\b{NUMBER} (day|week)s?\b"
    if match := re.search(amount + r" (later|earlier)\b", text):
        sign = 1 if match[3] == "later" else -1
    elif match := re.search(r"\b(?:push|move|shift|delay|bring)\b.*?" + amount, text):
        sign = -1 if re.search(r"\b(forward|up|earlier)\b", text) else 1
    else:
        return None
    return timedelta(days=sign * count(match[1]) * (7 if match[2] == "week" else 1))


def assumed_day(message: str, today: date) -> date:
    """A day to start from when none was given: the middle of a named month, or two weeks from now."""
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
    return day if day <= today + timedelta(days=MAX_DAYS) else today + timedelta(days=14)
