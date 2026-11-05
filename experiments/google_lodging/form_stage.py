"""Compact lodging forms into one learned semantic-stage choice."""

from __future__ import annotations

import copy
import re
import unicodedata
from datetime import date

QUESTION_ID = "lodging_stage"
FILTER_QUESTION_ID = "lodging_filter"
STAGE_TEXT = {
    "set_location": "replace the location with the requested place",
    "open_calendar": "open the check-in calendar to set the requested dates",
    "open_guests": "open the traveler menu to set the requested adult count",
    "decrease_adults": "decrease the adult count toward the requested count",
    "increase_adults": "increase the adult count toward the requested count",
    "confirm_guests": "confirm the requested adult count",
    "wait": "wait for submitted lodging results or a menu transition",
    "done": "finish because all requested lodging results are visibly satisfied",
}

FILTER_CATEGORY_MARKERS = {
    "guest_rating": "guest rating",
    "amenity": "amenities",
    "property_type": "property type",
}
FILTER_INSTRUCTIONS = (
    "Choose the visible control that applies pending_filter. Prefer the requested exact "
    "filter option; if it is not visible, open the requested filter category. Never choose "
    "a different option merely because it is semantically related."
)
STAGE_INSTRUCTIONS = (
    "Choose the single next lodging workflow stage. Correct location first, then dates, "
    "then adults, then apply each requested filter, then wait for visible results, then finish."
)


class RequestedFilterUnavailable(RuntimeError):
    """The open, fully observed filter panel does not offer the requested value."""


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _ascii_words(value: object) -> list[str]:
    folded = unicodedata.normalize("NFKD", _fold(value)).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", folded)


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, start=1):
        current = [row]
        for column, right_char in enumerate(right, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column] + 1,
                    previous[column - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def location_primary_matches(requested: object, observed: object) -> bool:
    """Match Google's harmless city spelling variants without matching properties."""
    requested_words = _ascii_words(str(requested).split(",", 1)[0])
    requested_all = set(_ascii_words(requested))
    observed_words = _ascii_words(observed)
    if not requested_words or not observed_words:
        return False
    observed_text = " ".join(observed_words)
    requested_text = " ".join(requested_words)
    safe_extras = {
        "apartment",
        "apartments",
        "capital",
        "city",
        "continent",
        "country",
        "county",
        "district",
        "hotel",
        "hotels",
        "in",
        "of",
        "province",
        "region",
        "rental",
        "rentals",
        "republic",
        "state",
        "the",
        "vacation",
    }
    if requested_text in observed_text:
        return set(observed_words) - requested_all <= safe_extras
    # Google sometimes canonicalizes a city by one or two letters (for
    # example Marrakesh -> Marrakech). Apply the tolerance only to long words;
    # short city names such as Milan/Miami remain distinct.
    fuzzy_match = all(
        any(
            len(wanted) >= 7
            and len(candidate) >= 7
            and _edit_distance(wanted, candidate) <= 2
            for candidate in observed_words
        )
        for wanted in requested_words
    )
    if not fuzzy_match:
        return False
    unmatched = {
        candidate
        for candidate in observed_words
        if candidate not in requested_all
        and not any(
            len(wanted) >= 7 and len(candidate) >= 7 and _edit_distance(wanted, candidate) <= 2
            for wanted in requested_words
        )
    }
    return unmatched <= safe_extras


def _stage_for_candidate(label: str, description: object) -> str | None:
    text = _fold(description)
    operation = label.split(":", 1)[0]
    if operation == "TYPE_TEXT" and "search for places" in text:
        return "set_location"
    if operation == "CLICK" and "check-in" in text and "date 20" not in text:
        return "open_calendar"
    if operation == "CLICK" and "number of travelers" in text:
        return "open_guests"
    if operation == "CLICK" and any(marker in text for marker in ("remove adult", "remove traveler")):
        return "decrease_adults"
    if operation == "CLICK" and any(marker in text for marker in ("add adult", "add traveler")):
        return "increase_adults"
    if operation == "CLICK" and re.search(r"\bdone\b", text):
        return "confirm_guests"
    if label == "WAIT":
        return "wait"
    if label == "DONE":
        return "done"
    return None


def _element_value(elements: list[dict], marker: str) -> str | None:
    for element in elements:
        if marker in _fold(element.get("label")):
            return str(element.get("value") or "") or None
    return None


def _date_value_matches(value: str | None, expected: str) -> bool:
    if not value:
        return False
    wanted = date.fromisoformat(expected)
    folded = _fold(value)
    return any(
        marker in folded
        for marker in (
            _fold(f"{wanted:%a, %b} {wanted.day}"),
            _fold(f"{wanted:%b} {wanted.day}"),
            _fold(f"{wanted:%B} {wanted.day}"),
        )
    )


def _task_filters(task: dict) -> list[dict]:
    return [dict(item) for item in task.get("filters", [])]


def _filter_key(spec: dict) -> str:
    value = re.sub(r"[^a-z0-9]+", "_", _fold(spec["value"])).strip("_")
    return f"{spec['kind']}:{value}"


def _filter_value_matches(label: object, spec: dict) -> bool:
    folded = _fold(label)
    value = _fold(spec["value"])
    primary = folded.split(",", 1)[0].strip()
    if spec["kind"] == "guest_rating":
        primary = primary.removesuffix(" guest rating").removesuffix(" rating").strip().replace(".0+", "+")
        return primary == value.replace(".0+", "+")
    if spec["kind"] == "property_type":
        singular = value.rstrip("s")
        return primary in {singular, singular + "s"}
    return primary == value


def _filter_selected(element: dict, spec: dict) -> bool:
    label = _fold(element.get("label"))
    category = FILTER_CATEGORY_MARKERS[spec["kind"]]
    role = _fold(element.get("role"))
    if not _filter_value_matches(label, spec):
        return False
    if category not in label and role not in {"checkbox", "radio"}:
        return False
    state_selected = any(str(element.get(key, "")).casefold() == "true" for key in ("selected", "checked"))
    label_selected = "selected" in label and "not selected" not in label
    return state_selected or label_selected


def _history_filter_checks(recent: list[dict], task: dict) -> dict[str, bool]:
    return {
        _filter_key(spec): any(
            _filter_value_matches(item.get("action"), spec)
            and _fold(item.get("kind")) not in {"wait", "lodging_filter_scroll"}
            for item in recent
        )
        for spec in _task_filters(task)
    }


def lodging_filter_checks(
    elements: list[dict],
    task: dict,
    recent: list[dict] | None = None,
) -> dict[str, bool]:
    """Return visible selected-state evidence for each requested filter."""
    visible = {
        _filter_key(spec): any(_filter_selected(element, spec) for element in elements) for spec in _task_filters(task)
    }
    if recent is None:
        return visible
    executed = _history_filter_checks(recent, task)
    return {key: selected or executed[key] for key, selected in visible.items()}


def _active_filter_category(recent: list[dict]) -> str | None:
    """Return the category of the currently open sheet from actions since its last close."""
    after_close = []
    for item in recent:
        if "close dialog" in _fold(item.get("action")):
            after_close = []
        else:
            after_close.append(item)
    for item in reversed(after_close):
        action = _fold(item.get("action"))
        if "all filters" in action:
            return "all"
        for kind, marker in FILTER_CATEGORY_MARKERS.items():
            if marker in action:
                return kind
    return None


def _filter_candidates(
    question: dict,
    pending: dict,
    recent: list[dict],
) -> tuple[dict[str, str], dict[str, str]]:
    """Expose only controls relevant to one pending filter category."""
    category = FILTER_CATEGORY_MARKERS[pending["kind"]]
    active_category = _active_filter_category(recent)
    category_open = active_category in {pending["kind"], "all"}
    candidates: list[tuple[str, str]] = []
    fallback: list[tuple[str, str]] = []
    for source_label, description in question.get("criteria", {}).items():
        if ":" not in str(source_label) and "scroll filter options" in _fold(description):
            fallback.append((str(source_label), "scroll within requested filter options"))
            continue
        parts = str(source_label).split(":", 2)
        if len(parts) < 2 or parts[0] != "CLICK":
            continue
        candidate = description if isinstance(description, dict) else {"element": description}
        raw_label = re.sub(r"^\[\d+\]\s*", "", str(candidate.get("element", description)))
        raw_label = re.sub(r"^click\s+(?:button|checkbox|radio)\s+", "", raw_label, flags=re.I)
        label = _fold(raw_label)
        role = _fold(candidate.get("role"))
        if "all filters" in label:
            fallback.append((str(source_label), raw_label))
            continue
        already_selected = "selected" in label and "not selected" not in label
        exact_value = _filter_value_matches(label, pending)
        if already_selected and not exact_value:
            continue
        relevant = (
            category in label or (category_open and role in {"checkbox", "radio"}) or (category_open and exact_value)
        )
        if relevant:
            if exact_value:
                relation = "requested exact filter option"
            elif category in label and _fold(pending["value"]) not in label:
                relation = (
                    "opens requested filter category" if label.startswith(category) else "different filter option"
                )
            else:
                relation = "different filter option"
            # If the requested value is not in the compact bar, unrelated
            # visible chips are not valid actions. Fall through to All
            # filters, which opens the full observed option list.
            if exact_value or relation == "opens requested filter category" or category_open:
                candidates.append((str(source_label), f"{relation}: {raw_label}"))
    if candidates and category_open:
        # The requested value can be below the current internal-scroll
        # viewport. When it is absent, scrolling is the only useful action;
        # do not substitute a merely related visible checkbox.
        if not any(item[1].startswith("requested exact") for item in candidates):
            candidates = []
    elif candidates:
        exact_or_opener = [item for item in candidates if item[1].startswith(("requested exact", "opens requested"))]
        candidates = exact_or_opener
    if not candidates:
        candidates = fallback
    criteria = {
        f"filter_{index}": f"click visible filter control: {label}"
        for index, (_, label) in enumerate(candidates, start=1)
    }
    labels = {f"filter_{index}": source_label for index, (source_label, _) in enumerate(candidates, start=1)}
    return criteria, labels


def _filter_close_candidates(question: dict) -> tuple[dict[str, str], dict[str, str]]:
    for source_label, description in question.get("criteria", {}).items():
        parts = str(source_label).split(":", 2)
        if len(parts) < 2 or parts[0] != "CLICK":
            continue
        candidate = description if isinstance(description, dict) else {"element": description}
        raw_label = re.sub(r"^\[\d+\]\s*", "", str(candidate.get("element", description)))
        if "close dialog" in _fold(raw_label):
            return (
                {"confirm_filters": "close the filter sheet after applying requested filters"},
                {"confirm_filters": str(source_label)},
            )
    return {}, {}


def _all_filters_candidates(question: dict) -> tuple[dict[str, str], dict[str, str]]:
    for source_label, description in question.get("criteria", {}).items():
        parts = str(source_label).split(":", 2)
        if len(parts) < 2 or parts[0] != "CLICK":
            continue
        candidate = description if isinstance(description, dict) else {"element": description}
        raw_label = re.sub(r"^\[\d+\]\s*", "", str(candidate.get("element", description)))
        if "all filters" in _fold(raw_label):
            return (
                {"open_all_filters": "open the shared filter sheet for all requested filters"},
                {"open_all_filters": str(source_label)},
            )
    return {}, {}


def lodging_stage_request(body: dict, task: dict) -> tuple[dict, dict[str, str]] | None:
    """Return a semantic lodging-stage request and stage-to-source labels."""
    question = body.get("questions", {}).get("action") or body.get("questions", {}).get("lodging_action")
    if not question:
        return None
    stage_labels: dict[str, str] = {}
    criteria = {}
    question_id = QUESTION_ID
    for label, description in question.get("criteria", {}).items():
        stage = _stage_for_candidate(str(label), description)
        if stage and stage not in stage_labels:
            stage_labels[stage] = str(label)
            criteria[stage] = STAGE_TEXT[stage]
    if not criteria:
        return None

    state = body.get("state", {})
    elements = state.get("elements", [])
    current_adults = None
    for element in elements:
        match = re.search(r"current number of travelers is (\d+)", _fold(element.get("label")))
        if match:
            current_adults = int(match.group(1))
            break
    recent = state.get("recent_actions", [])
    if current_adults is None:
        # The open guest popover exposes +/- buttons but not its numeric text
        # as an action. Recover the observed count from the control that opened
        # it, then apply any executed +/- actions that followed.
        for item in recent:
            action = _fold(item.get("action"))
            match = re.search(r"current number of travelers is (\d+)", action)
            if match:
                current_adults = int(match.group(1))
            elif current_adults is not None and any(marker in action for marker in ("remove adult", "remove traveler")):
                current_adults = max(1, current_adults - 1)
            elif current_adults is not None and any(marker in action for marker in ("add adult", "add traveler")):
                current_adults += 1
    compact = {
        "surface": task["surface"],
        "requested_location": task["location"],
        "current_location": _element_value(elements, "search for places"),
        "location_menu_open": any(_fold(element.get("role")) == "option" for element in elements),
        "requested_check_in": task["check_in"],
        "requested_check_out": task["check_out"],
        "current_check_in": _element_value(elements, "check-in"),
        "current_check_out": _element_value(elements, "check-out"),
        "requested_adults": task["adults"],
        "current_adults": current_adults,
        "guest_menu_open": any(
            marker in _fold(element.get("label"))
            for element in elements
            for marker in ("add adult", "remove adult", "add traveler", "remove traveler")
        ),
        "results": (
            "visible"
            if "matching property results visible" in _fold(state.get("page", {}).get("text"))
            else "not_verified"
        ),
        "requested_filters": _task_filters(task),
        "filter_status": lodging_filter_checks(elements, task, recent),
        "last_action": recent[-1] if recent else None,
    }
    compact["filter_panel_open"] = any(
        marker in _fold(element.get("label")) for element in elements for marker in ("clear all", "close dialog")
    )
    location_satisfied = location_primary_matches(task["location"], compact["current_location"])
    if location_satisfied:
        # Keep harmless Google spelling canonicalization out of the learned
        # stage decision. The raw value remains available to the verifier.
        compact["current_location"] = task["location"]
    check_in_satisfied = _date_value_matches(compact["current_check_in"], task["check_in"])
    check_out_satisfied = _date_value_matches(compact["current_check_out"], task["check_out"])
    pending_filter = next(
        (spec for spec in _task_filters(task) if not compact["filter_status"].get(_filter_key(spec), False)),
        None,
    )
    if compact["filter_panel_open"]:
        if pending_filter is not None:
            filter_criteria, filter_labels = _filter_candidates(
                question,
                pending_filter,
                recent,
            )
            compact["pending_filter"] = pending_filter
            panel_controls_observed = any(
                _fold(element.get("role")) in {"checkbox", "radio"}
                for element in elements
            ) and any("close dialog" in _fold(element.get("label")) for element in elements)
            if not filter_criteria and panel_controls_observed:
                active_category = _active_filter_category(recent)
                if active_category not in {pending_filter["kind"], "all"}:
                    filter_criteria, filter_labels = _filter_close_candidates(question)
                if not filter_criteria:
                    raise RequestedFilterUnavailable(
                        "Google's fully observed filter panel does not expose "
                        f"{pending_filter['kind']}={pending_filter['value']!r}"
                    )
        else:
            filter_criteria, filter_labels = _filter_close_candidates(question)
        if filter_criteria:
            criteria = filter_criteria
            stage_labels = filter_labels
            question_id = FILTER_QUESTION_ID
    elif not location_satisfied and "set_location" in criteria:
        criteria = {"set_location": criteria["set_location"]}
        stage_labels = {"set_location": stage_labels["set_location"]}
    elif not (check_in_satisfied and check_out_satisfied) and "open_calendar" in criteria:
        criteria = {"open_calendar": criteria["open_calendar"]}
        stage_labels = {"open_calendar": stage_labels["open_calendar"]}
    elif current_adults != task["adults"]:
        wanted_stage = (
            "open_guests"
            if not compact["guest_menu_open"]
            else "decrease_adults"
            if current_adults is not None and current_adults > task["adults"]
            else "increase_adults"
        )
        if wanted_stage in criteria:
            criteria = {wanted_stage: criteria[wanted_stage]}
            stage_labels = {wanted_stage: stage_labels[wanted_stage]}
    elif compact["guest_menu_open"] and "confirm_guests" in criteria:
        criteria = {"confirm_guests": criteria["confirm_guests"]}
        stage_labels = {"confirm_guests": stage_labels["confirm_guests"]}
    elif (
        location_satisfied
        and check_in_satisfied
        and check_out_satisfied
        and current_adults == task["adults"]
        and not compact["guest_menu_open"]
    ):
        if pending_filter is not None:
            filter_criteria, filter_labels = (
                _all_filters_candidates(question)
                if len(_task_filters(task)) > 1
                else ({}, {})
            )
            if not filter_criteria:
                filter_criteria, filter_labels = _filter_candidates(
                    question,
                    pending_filter,
                    recent,
                )
            if filter_criteria:
                criteria = filter_criteria
                stage_labels = filter_labels
                compact["pending_filter"] = pending_filter
                question_id = FILTER_QUESTION_ID
    all_satisfied = (
        location_satisfied
        and check_in_satisfied
        and check_out_satisfied
        and current_adults == task["adults"]
        and all(compact["filter_status"].values())
        and compact["results"] == "visible"
    )
    # DONE is a harness-level candidate on every page.  It is not a valid
    # lodging action until the task's observable requirements are satisfied.
    # Removing it earlier prevents transient post-click states from becoming
    # false terminal decisions while leaving the learned model in control.
    if not all_satisfied:
        criteria.pop("done", None)
        stage_labels.pop("done", None)
    request = {
        "model": body.get("model"),
        "state": compact,
        "questions": {
            question_id: {
                "type": "choice",
                "criteria": criteria,
                "instructions": FILTER_INSTRUCTIONS if question_id == FILTER_QUESTION_ID else STAGE_INSTRUCTIONS,
            }
        },
    }
    return request, stage_labels


def with_indexed_state(stage_request: dict, record_body: dict) -> dict:
    """Record the compact request plus indexed elements for trajectory audit."""
    result = copy.deepcopy(stage_request)
    result["state"]["source_elements"] = record_body.get("state", {}).get("elements", [])
    return result
