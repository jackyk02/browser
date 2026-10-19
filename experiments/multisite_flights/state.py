"""Site-neutral compact state for matched flight-search co-training."""

from __future__ import annotations

import copy
import re
from calendar import month_abbr, month_name

from experiments.browser_eval.stable_flight_state import (
    _canonical_calendar_candidate,
    _canonical_recent_action,
    _stable_element,
    normalize_price_free_calendar_body,
)

GLOBAL_EXACT = {
    "skip to main content",
    "sign in",
    "register",
    "register an account",
    "customer support",
    "support",
    "trips",
    "open app",
    "feedback",
    "list your property",
    "communication center",
    "learn more about one key",
    "privacy statement",
    "terms of service",
    "booking.com flights homepage",
    "expedia logo",
}

GLOBAL_CONTAINS = (
    "prices in u.s. dollar",
    "language: english",
)

MONTH_NUMBERS = {
    name.casefold(): number
    for number in range(1, 13)
    for name in (month_name[number], month_abbr[number])
}
GOAL_DATE = re.compile(
    r"\bon\s+([A-Za-z]+)\s+(\d{1,2}),\s+\d{4}\b",
    re.IGNORECASE,
)
EXPEDIA_DATE_BUTTON = re.compile(
    r"\bDate,\s*[A-Za-z]+,\s*([A-Za-z]+)\s+(\d{1,2})\b",
    re.IGNORECASE,
)
GOAL_ROUTE = re.compile(
    r"\bfrom\s+(.+?)\s+to\s+(.+?)\s+on\s+[A-Za-z]+\s+\d{1,2},\s+\d{4}\b",
    re.IGNORECASE,
)
ORIGIN_MARKERS = ("leaving from", "where from", "origin", "departing from")
DESTINATION_MARKERS = (
    "going to",
    "where to",
    "destination",
    "arriving at",
    "arrival airport or city",
)


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _candidate_text(value: object) -> str:
    text = _fold(value)
    return re.sub(
        r"^(click|type text into|select)\s+(button|link|tab|textbox|menuitem)?\s*",
        "",
        text,
    )


def _drop_candidate(value: object) -> bool:
    target = _candidate_text(value)
    return target in GLOBAL_EXACT or any(marker in target for marker in GLOBAL_CONTAINS)


def _goal_month_day(body: dict) -> tuple[int, int] | None:
    instructions = body.get("questions", {}).get("action", {}).get("instructions", {})
    match = GOAL_DATE.search(str(instructions.get("goal", "")))
    if match is None:
        return None
    month = MONTH_NUMBERS.get(match.group(1).casefold())
    return (month, int(match.group(2))) if month is not None else None


def normalize_expedia_date_labels(body: dict) -> dict:
    """Replace Expedia's volatile collapsed date with its goal-relative state.

    Expedia initializes the collapsed date button from the current day, so the
    literal weekday/month/day changes even when the browser decision does not.
    The model only needs to know whether the requested date is already selected.
    Expanded calendar-day candidates are intentionally left untouched.
    """
    result = copy.deepcopy(body)
    requested = _goal_month_day(result)
    if requested is None:
        return result

    def normalize(value: object) -> object:
        if not isinstance(value, str):
            return value

        def replace(match: re.Match[str]) -> str:
            month = MONTH_NUMBERS.get(match.group(1).casefold())
            observed = (month, int(match.group(2))) if month is not None else None
            status = "requested date selected" if observed == requested else "another date selected"
            return f"Date, {status}"

        return EXPEDIA_DATE_BUTTON.sub(replace, value)

    action = result.get("questions", {}).get("action", {})
    action["criteria"] = {
        label: normalize(description)
        for label, description in action.get("criteria", {}).items()
    }
    state = result.get("state", {})
    for element in state.get("elements", []):
        element["label"] = normalize(element.get("label", ""))
    page = state.get("page", {})
    page["text"] = normalize(page.get("text", ""))
    return result


def _route_field(label: object) -> str | None:
    folded = _fold(label)
    if any(marker in folded for marker in ORIGIN_MARKERS):
        return "origin"
    if any(marker in folded for marker in DESTINATION_MARKERS):
        return "destination"
    return None


def _requested_route(body: dict) -> dict[str, str]:
    instructions = body.get("questions", {}).get("action", {}).get("instructions", {})
    match = GOAL_ROUTE.search(str(instructions.get("goal", "")))
    if match is None:
        return {}
    return {"origin": _fold(match.group(1)), "destination": _fold(match.group(2))}


def _requested_value_present(value: object, requested: str) -> bool:
    observed = _fold(value)
    if not observed or not requested:
        return False
    requested_city = requested.split(" (", 1)[0]
    code = re.search(r"\(([a-z]{3})\)", requested)
    return requested_city in observed or bool(code and code.group(1) in observed)


def annotate_candidate_status(body: dict) -> dict:
    """Put compact current/goal-relative status on each target candidate.

    CLM embeds candidate text independently from the browser state. These tags
    expose facts that are otherwise only present on the state side, such as an
    already-selected tab or a nonempty field containing the wrong route value.
    The tags use a small provider-neutral vocabulary and never include route
    names, so their action embeddings remain reusable across tasks.
    """
    result = copy.deepcopy(body)
    question = result.get("questions", {}).get("action", {})
    criteria = question.get("criteria", {})
    elements = {
        str(element.get("index")): element
        for element in result.get("state", {}).get("elements", [])
    }
    requested = _requested_route(result)
    annotated = {}
    for candidate, description in criteria.items():
        parts = str(candidate).split(":", 1)
        element = elements.get(parts[1]) if len(parts) == 2 else None
        tags = []
        if element is not None:
            if str(element.get("selected", "")).casefold() == "true" or str(
                element.get("checked", "")
            ).casefold() == "true":
                tags.append("already selected")
            if "expanded" in element:
                tags.append(
                    "expanded" if str(element["expanded"]).casefold() == "true" else "collapsed"
                )
            if str(element.get("disabled", "")).casefold() == "true":
                tags.append("disabled")

            field = _route_field(element.get("label", ""))
            if field is not None:
                tags.append(f"{field} field")
                value = str(element.get("value", "")).strip()
                if not value:
                    tags.append("requested value missing")
                elif _requested_value_present(value, requested.get(field, "")):
                    tags.append("requested value present")
                else:
                    tags.append("different value present")

        suffix = f" | {'; '.join(tags)}" if tags else ""
        annotated[candidate] = f"{description}{suffix}"
    question["criteria"] = annotated
    return result


def normalize_travel_body(
    body: dict,
    site: str,
    required_labels: set[str] | None = None,
    *,
    retain_indices: bool = False,
) -> dict:
    """Compact a live request without assuming Google-specific controls.

    Navigation chrome is removed by semantic label. Form tabs such as One-way
    remain available on every site. Date price text is stripped using the same
    cache-friendly calendar representation as the Google Flights experiment.
    """
    result = copy.deepcopy(body)
    required = required_labels or set()
    question = result["questions"]["action"]
    criteria = question.get("criteria", {})
    kept = {
        label: _canonical_calendar_candidate(value)
        for label, value in criteria.items()
        if label in required or not _drop_candidate(value)
    }
    question["criteria"] = kept
    result = annotate_candidate_status(result)

    kept_indices = {
        label.split(":", 2)[1]
        for label in kept
        if ":" in label and label.split(":", 2)[1].isdigit()
    }
    state = result["state"]
    state["site"] = site
    elements = [
        _stable_element(element, retain_indices)
        for element in state.get("elements", [])
        if str(element.get("index", "")) in kept_indices
    ]
    state["elements"] = elements
    state["recent_actions"] = [
        _canonical_recent_action(item)
        for item in state.get("recent_actions", [])[-8:]
    ]

    page = state.setdefault("page", {})
    summary = [f"site: {site}"]
    for element in elements:
        label = re.sub(r"\s+", " ", str(element.get("label", ""))).strip()
        value = re.sub(r"\s+", " ", str(element.get("value", ""))).strip() or "<empty>"
        flags = [
            f"{key}={str(element[key]).lower()}"
            for key in ("expanded", "selected", "checked", "disabled")
            if key in element
        ]
        suffix = f" ({', '.join(flags)})" if flags else ""
        summary.append(f"{element.get('role', 'element')}: {label} = {value}{suffix}")
    page["text"] = "\n".join(summary)
    result = normalize_price_free_calendar_body(result)
    if site == "expedia":
        result = normalize_expedia_date_labels(result)
    return result
