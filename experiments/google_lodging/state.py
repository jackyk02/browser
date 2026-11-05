"""Compact, cache-friendly state for Google Hotels and Vacation Rentals."""

from __future__ import annotations

import copy
import re
import unicodedata

from experiments.browser_eval.stable_flight_state import (
    _canonical_calendar_candidate,
    _canonical_recent_action,
    _stable_element,
    normalize_price_free_calendar_body,
)

GLOBAL_EXACT = {
    "main menu",
    "google",
    "skip to main content",
    "accessibility feedback",
    "explore",
    "flights",
    "hotels",
    "vacation rentals",
    "google apps",
    "sign in",
}

FORM_MARKERS = (
    "search for places",
    "check-in",
    "check-out",
    "traveler",
    "adult",
    "child",
    "room",
    "clear",
    "done",
    "next",
    "previous",
)

FILTER_MARKERS = (
    "all filters",
    "close dialog",
    "guest rating",
    "amenities",
    "property type",
    "free cancellation",
)

LODGING_AUTOCOMPLETE_QUESTION_ID = "lodging_autocomplete"
LODGING_QUERY_MARKERS = {
    "accommodation",
    "apartments",
    "best places",
    "beach resorts",
    "flights",
    "hostels",
    "hotel",
    "hotels",
    "lodging",
    "rentals",
    "resorts",
    "vacation",
    "where to stay",
}
REGIONAL_INDICATOR_RE = re.compile(r"[\U0001F1E6-\U0001F1FF]")
RENTAL_QUERY_MARKERS = {"apartment", "apartments", "rental", "rentals", "vacation"}
GEOGRAPHIC_EXTRAS = {
    "city",
    "continent",
    "country",
    "county",
    "district",
    "in",
    "of",
    "province",
    "region",
    "state",
}
QUERY_EXTRAS = LODGING_QUERY_MARKERS | {
    "all",
    "cheap",
    "inclusive",
    "luxury",
    "near",
}


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _word_tokens(value: object) -> set[str]:
    ascii_value = unicodedata.normalize("NFKD", _fold(value)).encode("ascii", "ignore").decode()
    return set(re.findall(r"[a-z0-9]+", ascii_value))


def _location_tokens(value: object) -> set[str]:
    """Normalize punctuation and generic lodging suffixes for autocomplete."""
    tokens = _word_tokens(value)
    return tokens - {"hotel", "hotels", "rental", "rentals", "vacation", "places", "stay", "to"}


def lodging_location_candidate_kind(
    requested_location: object,
    option: object,
    surface: str,
) -> str:
    """Classify a suggestion without accepting similarly named properties.

    Google mixes geographic entities, generic search completions, and named
    properties in the same option list. A primary-name substring is not enough:
    ``Africa Town Plaza`` must not satisfy a request for ``Africa``.
    """
    requested_parts = [_word_tokens(part) for part in str(requested_location).split(",", 1)]
    primary_tokens = requested_parts[0] if requested_parts else set()
    requested_tokens = set().union(*requested_parts)
    option_tokens = _word_tokens(option)
    folded = _fold(option)
    if not primary_tokens or not primary_tokens <= option_tokens:
        return "different candidate"
    extras_from_full = option_tokens - requested_tokens
    extras_from_primary = option_tokens - primary_tokens
    # Google also emits ordinary search completions such as
    # ``baku azerbaijan continent``.  For a city-qualified request, a trailing
    # country/continent token is a query topic rather than a place descriptor;
    # explicit ``City in`` and ``Capital of`` labels remain geographic below.
    qualified_city = len(requested_parts) > 1 and bool(requested_parts[1])
    ambiguous_query_suffix = qualified_city and bool(
        extras_from_full & {"continent", "country"}
    )
    full_geographic = (
        requested_tokens <= option_tokens
        and extras_from_full <= GEOGRAPHIC_EXTRAS
        and not ambiguous_query_suffix
    )
    primary_exact = option_tokens == primary_tokens
    explicit_city = " city in " in f" {folded} "
    explicit_capital = " capital of " in f" {folded} "
    if (
        (primary_exact or full_geographic or explicit_city or explicit_capital)
        and not REGIONAL_INDICATOR_RE.search(str(option))
    ):
        return "geographic place entity"
    safe_query = (
        requested_tokens <= option_tokens
        and bool(extras_from_full)
        and extras_from_full <= QUERY_EXTRAS
        and bool(option_tokens & LODGING_QUERY_MARKERS)
    )
    if safe_query and surface == "vacation_rentals" and option_tokens & RENTAL_QUERY_MARKERS:
        return "vacation-rental query fallback"
    safe_primary_rental_query = (
        surface == "vacation_rentals"
        and bool(extras_from_primary)
        and extras_from_primary <= GEOGRAPHIC_EXTRAS | QUERY_EXTRAS
        and bool(option_tokens & RENTAL_QUERY_MARKERS)
    )
    if safe_primary_rental_query:
        return "vacation-rental query fallback"
    if safe_query:
        return "primary location query fallback"
    return "likely named property or unrelated suggestion"


def _element_for_candidate(body: dict, candidate: str) -> dict | None:
    parts = str(candidate).split(":", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        return None
    return next(
        (element for element in body.get("state", {}).get("elements", []) if str(element.get("index")) == parts[1]),
        None,
    )


def _keep_candidate(body: dict, candidate: str, description: object) -> bool:
    if ":" not in str(candidate):
        return True
    element = _element_for_candidate(body, candidate)
    if element is None:
        return False
    label = _fold(element.get("label"))
    role = _fold(element.get("role"))
    if label in GLOBAL_EXACT:
        return False
    if role in {"option", "gridcell"}:
        return True
    if role in {"checkbox", "radio"}:
        return True
    if role == "button" and any(marker in label for marker in FILTER_MARKERS):
        return True
    if any(marker in label for marker in FORM_MARKERS):
        return True
    # Full Google date labels are canonicalized later.  Keeping this test on
    # the original description also supports synthetic/offline requests.
    if re.search(r"\b20\d{2}\b", str(description)):
        return True
    return False


def _result_summary(body: dict) -> str:
    state = body.get("state", {})
    raw = _fold(state.get("page", {}).get("text"))
    elements = state.get("elements", [])
    listing_like = sum(
        1
        for element in elements
        if _fold(element.get("role")) == "link"
        and any(
            marker in _fold(element.get("label"))
            for marker in ("stars", "per night", "reviews", "hotel", "apartment", "house")
        )
    )
    visible = listing_like >= 2 or bool(
        re.search(r"\b\d+\s+(?:properties?|results?|hotels?|vacation rentals?)\b", raw)
    )
    return "matching property results visible" if visible else "property results not yet verified"


def annotate_location_matches(body: dict, *, mode_question: bool = True) -> dict:
    """Expose typed-query relation for lodging autocomplete candidates."""
    result = copy.deepcopy(body)
    state = result.get("state", {})
    active = next(
        (
            element
            for element in state.get("elements", [])
            if element.get("role") == "combobox"
            and str(element.get("expanded", "")).casefold() == "true"
            and str(element.get("value") or "").strip()
        ),
        None,
    )
    if active is None:
        return result
    query = _fold(active.get("value"))
    query_tokens = _location_tokens(query)
    question = result.get("questions", {}).get("action", {})
    annotated = {}
    exact_seen = False
    for label, candidate in question.get("criteria", {}).items():
        element = _element_for_candidate(result, label)
        if element is None or element.get("role") != "option":
            annotated[label] = candidate
            continue
        option = _fold(element.get("label"))
        primary = option.split(",", 1)[0]
        option_tokens = _location_tokens(option)
        if query == primary or query == option or (query_tokens and query_tokens <= option_tokens):
            relation = "later exact" if exact_seen else "first exact"
            exact_seen = True
        elif primary.startswith(query):
            relation = "longer prefix"
        else:
            relation = "different"
        annotated[label] = f"click autocomplete option: {element.get('label', '')} | typed query relation: {relation}"
    question["criteria"] = annotated
    if mode_question and any(
        _element_for_candidate(result, label) is not None
        and _element_for_candidate(result, label).get("role") == "option"
        for label in annotated
    ):
        result["questions"]["autocomplete_action"] = result["questions"].pop("action")
    return result


def lodging_autocomplete_request(body: dict, task: dict) -> tuple[dict, dict[str, str]] | None:
    """Build a lodging-only place-entity choice from Google's suggestions.

    Google Hotels mixes navigational query completions (for example,
    ``barcelona spain hotels``) with an actual geographic entity (for example,
    ``Barcelona City in Spain``).  The Flights autocomplete mode was trained
    on airport suggestions and systematically prefers the former.  Preserve
    all observed options, but expose their generic semantic kind to a separate
    learned lodging mode.
    """
    question = body.get("questions", {}).get("autocomplete_action")
    if not question:
        return None
    raw_options: list[tuple[str, str]] = []
    criteria: dict[str, str] = {}
    labels: dict[str, str] = {}
    for source_label, description in question.get("criteria", {}).items():
        text = str(description)
        match = re.match(r"click autocomplete option:\s*(.*?)\s*\|", text, re.I)
        if not match:
            continue
        option = re.sub(r"\s+", " ", match.group(1)).strip()
        if not option:
            continue
        raw_options.append((str(source_label), option))
        labels[str(source_label)] = str(source_label)
    if len(raw_options) < 2:
        return None
    candidates_by_kind: dict[str, set[str]] = {}
    for source_label, option in raw_options:
        kind = lodging_location_candidate_kind(task["location"], option, task["surface"])
        candidates_by_kind.setdefault(kind, set()).add(source_label)
        criteria[source_label] = f"{kind}: {option}"
    has_entity = bool(candidates_by_kind.get("geographic place entity"))
    rental_fallbacks = candidates_by_kind.get("vacation-rental query fallback", set())
    if task["surface"] == "vacation_rentals" and rental_fallbacks:
        valid_prefix = "vacation-rental query fallback:"
    elif has_entity:
        valid_prefix = "geographic place entity:"
    elif candidates_by_kind.get("primary location query fallback"):
        valid_prefix = "primary location query fallback:"
    else:
        valid_prefix = None
    if valid_prefix is not None:
        criteria = {
            label: description for label, description in criteria.items() if description.startswith(valid_prefix)
        }
        labels = {label: labels[label] for label in criteria}
    state = body.get("state", {})
    active = next(
        (
            element
            for element in state.get("elements", [])
            if element.get("role") == "combobox" and str(element.get("expanded", "")).casefold() == "true"
        ),
        {},
    )
    retry_primary_city = False
    if valid_prefix is None:
        typed_query = str(active.get("value") or task["location"])
        primary_city = str(task["location"]).split(",", 1)[0].strip()
        fill_label = next(
            (
                str(label)
                for label, description in question.get("criteria", {}).items()
                if str(label).startswith("TYPE_TEXT:") and "search for places" in _fold(description)
            ),
            None,
        )
        if fill_label is None or _fold(typed_query) == _fold(primary_city):
            return None
        criteria = {
            fill_label: "retry location query with primary city text because no geographic place is offered"
        }
        labels = {fill_label: fill_label}
        retry_primary_city = True
    request = {
        "model": body.get("model"),
        "state": {
            "surface": task["surface"],
            "requested_location": task["location"],
            "typed_query": str(active.get("value") or task["location"]),
            "geographic_entity_available": has_entity,
            "retry_primary_city": retry_primary_city,
        },
        "questions": {
            LODGING_AUTOCOMPLETE_QUESTION_ID: {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Select the candidate matching requested_location and the requested lodging surface. "
                    "On Vacation rentals, prefer an explicit vacation-rental query over a hotel query. "
                    "Otherwise prefer a geographic place entity, then the primary location fallback."
                ),
            }
        },
    }
    return request, labels


def normalize_lodging_body(
    body: dict,
    surface: str,
    *,
    retain_indices: bool = False,
) -> dict:
    """Keep the active lodging form and remove volatile listing/sponsored cards."""
    result = copy.deepcopy(body)
    question = result["questions"]["action"]
    criteria = question.get("criteria", {})
    kept = {
        label: _canonical_calendar_candidate(description)
        for label, description in criteria.items()
        if _keep_candidate(result, label, description)
    }
    question["criteria"] = kept
    # Relation tagging needs the original indexed elements. Apply it before
    # replacing the live state with the compact index-free representation.
    result = annotate_location_matches(result)
    kept_indices = {label.split(":", 2)[1] for label in kept if ":" in label and label.split(":", 2)[1].isdigit()}
    state = result["state"]
    original_state = copy.deepcopy(state)
    state["surface"] = surface
    state["elements"] = [
        _stable_element(element, retain_indices)
        for element in original_state.get("elements", [])
        if str(element.get("index", "")) in kept_indices
    ]
    state["recent_actions"] = [_canonical_recent_action(item) for item in original_state.get("recent_actions", [])[-8:]]
    summary = [f"surface: {surface}", f"results: {_result_summary(body)}"]
    for element in state["elements"]:
        label = re.sub(r"\s+", " ", str(element.get("label", ""))).strip()
        value = re.sub(r"\s+", " ", str(element.get("value", ""))).strip() or "<empty>"
        flags = [
            f"{key}={str(element[key]).lower()}"
            for key in ("expanded", "selected", "checked", "disabled")
            if key in element
        ]
        suffix = f" ({', '.join(flags)})" if flags else ""
        summary.append(f"{element.get('role', 'element')}: {label} = {value}{suffix}")
    state["page"] = {
        "url": str(original_state.get("page", {}).get("url", "")).split("?", 1)[0],
        "title": original_state.get("page", {}).get("title", ""),
        "text": "\n".join(summary),
    }
    return normalize_price_free_calendar_body(result)


def route_lodging_action_mode(body: dict) -> dict:
    """Give non-autocomplete lodging decisions their own conditional mode."""
    result = copy.deepcopy(body)
    questions = result.get("questions", {})
    if "action" in questions and "autocomplete_action" not in questions:
        questions["lodging_action"] = questions.pop("action")
    return result
