"""One step of a hotel or vacation-rental search, with the evaluated lodging policy and verifier."""

from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import urlparse

from experiments.google_lodging.calendar import make_lodging_calendar_chooser
from experiments.google_lodging.form_stage import RequestedFilterUnavailable, _filter_value_matches
from experiments.google_lodging.prompts import LODGING_PROMPTS
from experiments.google_lodging.runner import make_location_text_helper, make_lodging_chooser, task_goal
from experiments.google_lodging.runner import verify as verify_stay
from experiments.google_lodging.state import lodging_location_candidate_kind

from .steps import (
    MAX_SETTLE,
    BadRequest,
    blocked,
    decide,
    looping,
    read_date,
    read_history,
    read_page,
    read_text,
    stop,
    stuck,
    waits,
)

SURFACES = ("hotels", "vacation_rentals")
RATINGS = (3.5, 4.0, 4.5)
MAX_ADULTS = 6
MAX_RESTORES = 3
# As Google labels them.
AMENITIES = ("Free Wi-Fi", "Pool", "Indoor pool", "Outdoor pool", "Hot tub", "Spa", "Fitness center", "Free breakfast",
             "Breakfast", "Free parking", "Parking", "Kitchen", "Pet-friendly", "Kid-friendly", "Air-conditioned",
             "Restaurant", "Bar", "Room service", "Beach access", "Wheelchair accessible", "EV charger",
             "Patio or deck", "Outdoor grill")
CHIP = re.compile(r", (not )?selected$", re.IGNORECASE)
DATE = re.compile(r"[A-Z][a-z]+day, ([A-Z][a-z]+ \d{1,2}, \d{4})")
PLACE = "Search for places"


def make_policy(config):
    def choose(page: dict, task: dict, history: list[dict]) -> dict:
        form = make_lodging_chooser(config, task)
        chooser = make_lodging_calendar_chooser(config, config.name, LODGING_PROMPTS, base_choose=form)
        return chooser(page, task_goal(task), history)

    return choose


def read_draft(raw) -> dict | None:
    """The stay so far; any part may be missing."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BadRequest("Invalid stay")
    amenities = raw.get("amenities") or []
    if not isinstance(amenities, list) or not all(item in AMENITIES for item in amenities):
        raise BadRequest("Invalid amenities")
    rating, price, adults = raw.get("min_rating"), raw.get("max_price_usd"), raw.get("adults") or 0
    stars = raw.get("stars") or []
    if not isinstance(stars, list) or not all(type(item) is int and 1 <= item <= 5 for item in stars):
        raise BadRequest("Invalid hotel class")
    if rating is not None and rating not in RATINGS:
        raise BadRequest("Invalid guest rating")
    if price is not None and (type(price) is not int or not 1 <= price <= 99_999):
        raise BadRequest("Invalid price")
    if type(adults) is not int or not 0 <= adults <= MAX_ADULTS:
        raise BadRequest(f"Choose 1 to {MAX_ADULTS} adults")
    return {
        "surface": "vacation_rentals" if raw.get("surface") == "vacation_rentals" else "hotels",
        "location": read_text(raw["location"], "place") if raw.get("location") else "",
        "check_in": read_date(raw["check_in"], "check-in") if raw.get("check_in") else "",
        "check_out": read_date(raw["check_out"], "check-out") if raw.get("check_out") else "",
        "adults": adults, "amenities": list(dict.fromkeys(amenities)), "min_rating": rating, "max_price_usd": price,
        "stars": sorted(set(stars)), "area": raw.get("area") is True,
    }


def read_task(raw) -> dict:
    stay = read_draft(raw)
    for key in ("location", "check_in", "check_out", "adults"):
        if not stay[key]:
            raise BadRequest(f"Missing {key.replace('_', '-')}")
    if stay["check_out"] <= stay["check_in"]:
        raise BadRequest("Check-out must be after check-in")
    # In the order of Google's filter sheet, which is only ever scrolled down.
    filters = [{"kind": "guest_rating", "value": f"{stay['min_rating']:g}+"}] if stay["min_rating"] else []
    if not raw.get("class_not_offered"):
        # The lodging policy has no kind for hotel class; it is one more named checkbox in the same sheet.
        filters += [{"kind": "amenity", "value": f"{count}-star"} for count in stay["stars"]]
    filters += [{"kind": "amenity", "value": value} for value in stay["amenities"]]
    return {"kind": "hotels", "filters": filters,
            # A city is typed as "Lisbon City"; an island or region has to be typed as it is.
            "location_query_style": "full" if stay["area"] else "city",
            **{key: stay[key] for key in ("surface", "location", "check_in", "check_out", "adults")}}


def verify(page: dict, task: dict, history: list[dict]) -> dict[str, bool]:
    """The independent verifier, with dates compared exactly.

    A date box shows "Tue, Nov 10". The weekday settles the year, so dates that
    Google had already filled in count without being clicked.
    """
    checks = dict(verify_stay(page, task, history)["checks"])
    del checks["exact_date_years"]
    values = {item["label"].strip(): str(item.get("value") or "").strip()
              for item in page["actions"] if item["kind"] == "fill"}
    for key, label in (("check_in", "Check-in"), ("check_out", "Check-out")):
        day = date.fromisoformat(task[key])
        checks[key] = values.get(label) == f"{day:%a, %b} {day.day}"
    return checks


def contradicts(action: dict, task: dict, _page: dict) -> bool:
    """Whether an action would go against the stay the person asked for."""
    label = action["label"].strip()
    role = action.get("role")
    if role == "link" or "child" in label.casefold():
        return True
    if action["kind"] == "fill":
        return not label.startswith(PLACE)
    if match := DATE.search(label):
        return datetime.strptime(match[1], "%B %d, %Y").date().isoformat() not in {task["check_in"], task["check_out"]}
    if role == "option":
        return lodging_location_candidate_kind(task["location"], label, task["surface"]).startswith(
            ("likely named", "different"))
    if CHIP.search(label) and "filters" not in label.casefold():
        primary = label.split(",")[0].casefold()
        return ", selected" in label.casefold() or primary not in {"amenities", "guest rating"} and not any(
            _filter_value_matches(primary, spec) for spec in task["filters"])
    if role in {"checkbox", "radio"}:
        return not any(_filter_value_matches(label, spec) for spec in task["filters"])
    return False


def name_region(task: dict, page: dict, history: list[dict]) -> dict:
    """Complete a bare city with the region of the suggestion that was chosen for it."""
    if "," in task["location"] or not any(
        not contradicts({"role": "option", "kind": "click", "label": str(item["action"])}, task, page)
        for item in history if item["kind"] == "click" and task["location"].casefold() in str(item["action"]).casefold()
    ):
        return task
    value = next((str(item.get("value") or "") for item in page["actions"]
                  if item["kind"] == "fill" and item["label"].startswith(PLACE)), "")
    if not value.casefold().startswith(task["location"].casefold()):
        return task
    rest = re.sub(r"\b(hotels?|(vacation )?rentals?|city|in)\b", " ", value[len(task["location"]):],
                  flags=re.IGNORECASE)
    region = " ".join(rest.replace(",", " ").split())
    return {**task, "location": f"{task['location']}, {region}"} if region else task


def usable(page: dict) -> dict:
    """Leave out controls whose state is out of date or that an open panel covers."""
    labels = [item["label"].strip().casefold() for item in page["actions"]]
    guests = any(label.startswith(("add adult", "add traveler")) for label in labels)
    dialog = "close dialog" in labels
    return {**page, "actions": [item for item, label in zip(page["actions"], labels, strict=True) if not (
        guests and label.startswith("number of travelers")
        or dialog and item.get("role") == "button" and (label.startswith("all filters") or CHIP.search(label)))]}


def name_stars(task: dict, page: dict, history: list[dict]) -> dict:
    """Use Google's own wording for a hotel class, such as "5-star hotel", once it has been seen."""
    seen = [item["label"].split(",")[0].strip() for item in page["actions"]
            if item.get("role") in {"checkbox", "radio"}]
    seen += [str(item["action"]).split(",")[0].strip() for item in history if item["kind"] == "click"]
    filters = []
    for spec in task["filters"]:
        number = re.fullmatch(r"([1-5])-star", spec["value"])
        name = next((label for label in seen if number and re.match(rf"{number[1]}[- ]star\b", label, re.I)), None)
        filters.append({**spec, "value": name or spec["value"]})
    return {**task, "filters": filters}


def rescan(page: dict, history: list[dict]) -> dict | None:
    """Reopen the filter sheet at its top, when it was scrolled past the next filter while setting another."""
    chosen = False
    for item in reversed(history):
        label = str(item["action"]).strip().casefold()
        if label.startswith(("all filters", "amenities,", "guest rating,")):
            break
        chosen = chosen or item["kind"] == "click"
    close = next((item for item in page["actions"] if item["label"].strip().casefold() == "close dialog"), None)
    return close if chosen else None


def is_done(item: dict) -> bool:
    return str(item["action"]).strip().casefold().rstrip(". ") == "done"


def this_calendar(history: list[dict]) -> list[dict]:
    """Forget days clicked before the open calendar was opened or its Done button had no effect.

    A redraw can swallow a click. Then the calendar stays open, and the days have to be chosen again.
    """
    start = max((index for index, item in enumerate(history) if is_done(item) or (
        "check-in" in str(item["action"]).casefold() and not DATE.search(str(item["action"])))), default=0)
    return [item for index, item in enumerate(history) if index >= start or not DATE.search(str(item["action"]))]


def condense(history: list[dict]) -> list[dict]:
    """The policy sees the last few actions only, so scrolling must not push out what has been set."""
    return [item for item in history[:-1] if item["kind"] not in {"wait", "lodging_filter_scroll"}] + history[-1:]


def next_step(body: dict, choose) -> dict:
    """Return done, stop, restore (go back to the rentals tab) or one observed action."""
    task, page, history = read_task(body.get("task")), read_page(body.get("page")), read_history(body.get("history"))
    if problem := blocked(page):
        return problem
    location = urlparse(page["url"])
    if location.scheme != "https" or location.hostname != "www.google.com" or (
        not location.path.startswith(("/travel/hotels", "/travel/search"))
    ):
        return stop("left_hotels", "The tab is no longer on Google Hotels.")

    task = name_stars(name_region(task, page, history), page, history)
    checks = verify(page, task, history)
    dialog = any(item["label"].strip().casefold() == "close dialog" for item in page["actions"])
    if all(checks.values()) and not dialog:
        return {"type": "done", "checks": checks, "url": page["url"]}
    if problem := stuck(history, checks):
        return problem
    if task["surface"] == "vacation_rentals" and not checks["surface"] and checks["result_page"] and "ts=" in (
        location.query
    ):  # Google moves to Hotels when some places are chosen
        if sum(item["kind"] == "restore" for item in history) >= MAX_RESTORES:
            return stop("no_rentals", "Google keeps switching from vacation rentals to hotels for this place.", checks)
        return {"type": "restore", "checks": checks}

    wait = next((item for item in page["actions"] if item["kind"] == "wait"), None)
    settled = waits(history)
    pause = {"type": "act", "id": wait["id"], "text": None, "settle": True, "checks": checks} if (
        wait and settled < MAX_SETTLE) else None
    if not dialog and all(value for key, value in checks.items() if key != "visible_results"):
        return pause or stop("no_results", "Everything is filled in, but Google shows no places that match.", checks)
    recent, days = history, set()
    if any(DATE.search(item["label"]) for item in page["actions"] if item.get("role") != "link"):
        if history and is_done(history[-1]) and pause:
            return {**pause, "settle": False}  # it may only be closing
        recent = this_calendar(history)
        days = {match[1] for item in recent if (match := DATE.search(str(item["action"])))}

    def wrong(action: dict, stay: dict, shown: dict) -> bool:
        day = DATE.search(action["label"])  # after check-in, only check-out is left to choose
        return bool(day and day[1] in days and len(days) == 1) or contradicts(action, stay, shown)

    try:
        decision, action, rejected = decide(usable(page), task, condense(recent), choose, wrong)
    except RequestedFilterUnavailable:
        if close := rescan(page, history):
            return {"type": "act", "id": close["id"], "text": None, "checks": checks}
        if any("-star" in spec["value"].casefold() for spec in task["filters"]):
            close = next(item for item in page["actions"] if item["label"].strip().casefold() == "close dialog")
            # The list is trimmed to the class instead, and says so.
            return {"type": "act", "id": close["id"], "text": None, "checks": checks, "class_not_offered": True}
        missing = next((spec["value"] for spec in task["filters"] if not any(
            _filter_value_matches(item["action"], spec) for item in history)), "that")
        return stop("no_filter", f"Google does not offer the filter “{missing}” here. Ask again without it.", checks)
    except ValueError:  # the page has no usable control yet
        place = any(item.get("role") == "option" for item in page["actions"])
        return pause or stop(*(("no_place", f"Google does not list a place called {task['location']}.") if place else
                               ("no_controls", "The page is not showing the search form.")), checks)
    if decision is None:
        return pause or stop("contradiction", "The model kept choosing things that do not match your stay.", checks)
    if action is None:
        return pause or stop("model_stopped", "The model stopped before the search was confirmed.", checks)
    if problem := looping(action, history, checks):
        return problem
    text = make_location_text_helper(task)({"field": action})[0] if action["kind"] == "fill" else None
    return {"type": "act", "id": action["id"], "text": text, "checks": checks, "corrected": rejected,
            "retry": bool(task.get("_retry_location_primary")),
            "confidence": decision["confidence"], "latency_ms": decision["latency_ms"]}
