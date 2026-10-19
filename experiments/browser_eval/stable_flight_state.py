"""Stable CLM representation for live Google Flights browser states.

The browser harness remains unchanged.  This experiment-layer adapter removes
global Google navigation and discovery widgets that vary by browser profile,
while retaining the observed form, active dialogs, autocomplete options,
calendar controls, and recent actions.
"""

from __future__ import annotations

import copy
import re
from datetime import date

from .structure_calendar_specialist_dataset import _candidate_date

DROP_EXACT = {
    "main menu",
    "google",
    "skip to main content",
    "accessibility feedback",
    "explore",
    "flights",
    "hotels",
    "vacation rentals",
    "change appearance",
    "google apps",
    "sign in",
    "explore destinations",
    "explore deals with ai",
    "learn more about this section",
}

RESULTS_READY = re.compile(
    r"(?:\b\d+\s+results? returned\b|\btop flights\b|\bselect flight\b)",
    re.IGNORECASE,
)

MONTH_NAMES = {
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
}

MONTH_NUMBERS = {
    name.casefold(): index
    for index, name in enumerate(
        (
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ),
        start=1,
    )
}

GOAL_DATE = re.compile(
    r"\bon\s+(" + "|".join(MONTH_NAMES) + r")\s+(\d{1,2}),\s+(\d{4})\b",
    re.IGNORECASE,
)


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _drop_candidate(value: object) -> bool:
    text = _fold(value)
    # Candidate text begins with the executable operation and role.
    target = re.sub(r"^(click|type text into|select)\s+(button|link|tab)?\s*", "", text)
    if target in DROP_EXACT:
        return True
    # The home-page destination carousel is unrelated to the active form.
    # Autocomplete choices are options rather than tabs and are retained.
    if text.startswith("click tab "):
        return True
    return False


def _rendered_calendar_months(body: dict) -> set[str]:
    """Read the month headings that are actually rendered in the picker.

    Google sometimes exposes next-month date cells in the accessibility tree
    before that month is on screen. Those actions cannot be executed yet. The
    page text contains only rendered month headings, so it gives the unified
    policy a stable, executable candidate set without adding a specialist.
    """
    text = body.get("state", {}).get("page", {}).get("text", "")
    return {
        line.strip()
        for line in str(text).splitlines()
        if line.strip() in MONTH_NAMES
    }


def _offscreen_calendar_candidate(value: object, rendered_months: set[str]) -> bool:
    candidate = _candidate_date(value)
    if candidate is None or not rendered_months:
        return False
    return date.fromisoformat(candidate).strftime("%B") not in rendered_months


def _requested_date(body: dict) -> str | None:
    instructions = body.get("questions", {}).get("action", {}).get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else str(instructions)
    match = GOAL_DATE.search(goal)
    if not match:
        return None
    month, day, year = match.groups()
    try:
        return date(int(year), MONTH_NUMBERS[month.casefold()], int(day)).isoformat()
    except (KeyError, ValueError):
        return None


def _stable_element(element: dict, retain_index: bool = False) -> dict:
    """Keep semantic and stateful fields, excluding volatile DOM indices."""
    result = {
        key: copy.deepcopy(element[key])
        for key in (
            "role",
            "label",
            "value",
            "operations",
            "expanded",
            "selected",
            "checked",
            "disabled",
        )
        if key in element
    }
    if retain_index and "index" in element:
        result["index"] = element["index"]
    candidate_date = _candidate_date(result)
    if candidate_date:
        original = _fold(result.get("label"))
        marker = ""
        if "departure date" in original:
            marker = " selected departure"
        elif "return date" in original:
            marker = " selected return"
        result["label"] = f"date {candidate_date}{marker}"
    return result


def _canonical_calendar_candidate(value: object) -> object:
    """Remove volatile price text from a date action while preserving its identity."""
    candidate_date = _candidate_date(value)
    if candidate_date is None:
        return value
    text = str(value)
    role = "button" if re.match(r"^click\s+button\b", text, re.IGNORECASE) else ""
    return f"click {role + ' ' if role else ''}date {candidate_date}".strip()


def _canonical_recent_action(item: dict) -> dict:
    result = copy.deepcopy(item)
    action = result.get("action")
    candidate_date = _candidate_date(action) if action else None
    if candidate_date:
        result["action"] = f"date {candidate_date}"
    return result


def normalize_price_free_calendar_body(body: dict) -> dict:
    """Canonicalize a dense calendar without changing its executable labels.

    Google appends route-dependent price text to date-cell labels.  The price is
    irrelevant for exact-date tasks, but it prevents otherwise identical date
    candidates and browser states from sharing encoder-cache entries.  This
    transform keeps the original candidate IDs used by the executor and changes
    only the model-visible text.
    """
    result = copy.deepcopy(body)
    question = result.get("questions", {}).get("action", {})
    criteria = question.get("criteria", {})
    date_labels = {
        label: _candidate_date(value)
        for label, value in criteria.items()
    }
    if sum(value is not None for value in date_labels.values()) < 14:
        return result

    question["criteria"] = {
        label: _canonical_calendar_candidate(value)
        for label, value in criteria.items()
    }
    state = result.get("state", {})
    elements = []
    for element in state.get("elements", []):
        normalized = copy.deepcopy(element)
        candidate_date = _candidate_date(normalized)
        if candidate_date:
            original = _fold(normalized.get("label"))
            marker = ""
            if "departure date" in original:
                marker = " selected departure"
            elif "return date" in original:
                marker = " selected return"
            normalized["label"] = f"date {candidate_date}{marker}"
        elements.append(normalized)
    state["elements"] = elements
    state["recent_actions"] = [
        _canonical_recent_action(item)
        for item in state.get("recent_actions", [])
    ]

    summary = []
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
    state.setdefault("page", {})["text"] = "\n".join(summary)
    return result


def _flight_results_status(page: dict) -> str | None:
    """Reduce volatile result-page text to one verifier-aligned signal."""
    url = str(page.get("url", ""))
    if "/travel/flights/search?" not in url:
        return None
    return "visible" if RESULTS_READY.search(str(page.get("text", ""))) else "not yet visible"


def normalize_joint_body(
    body: dict,
    required_labels: set[str] | None = None,
    *,
    retain_indices: bool = False,
) -> dict:
    """Return a deterministic, compact joint-action request.

    ``required_labels`` is used only while building supervised data so a gold
    candidate is never removed by a future filtering rule.
    """
    result = copy.deepcopy(body)
    required = required_labels or set()
    question = result["questions"]["action"]
    criteria = question.get("criteria", {})
    rendered_months = _rendered_calendar_months(result)
    dense_calendar = sum(_candidate_date(value) is not None for value in criteria.values()) >= 14
    kept = {
        label: _canonical_calendar_candidate(value)
        for label, value in criteria.items()
        if label in required
        or (
            not _drop_candidate(value)
            and not (
                dense_calendar
                and _offscreen_calendar_candidate(value, rendered_months)
            )
        )
    }
    question["criteria"] = kept

    kept_indices = {
        label.split(":", 1)[1]
        for label in kept
        if ":" in label and label.split(":", 1)[1].isdigit()
    }
    state = result["state"]
    if dense_calendar:
        requested_date = _requested_date(result)
        if requested_date:
            state["requested_date"] = requested_date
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
    results_status = _flight_results_status(page)
    summary = [f"flight results: {results_status}"] if results_status else []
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
    return normalize_price_free_calendar_body(result)


def make_stable_joint_action_chooser(config, prompts, *, tagged_unified_policy: bool = False):
    """Create the r63-style joint chooser over normalized live requests."""
    import time

    from .joint_action import joint_request
    from .protocol import _post_json, _validate_choice, build_request

    def choose(state, goal, history):
        base, targets, controls, _ = build_request(state, goal, history, config.name, prompts)
        body, actions = joint_request(base, config.name)
        record_body = normalize_joint_body(body, retain_indices=True)
        body = normalize_joint_body(body)
        if tagged_unified_policy:
            from .unified_policy import tag_policy_request

            body = tag_policy_request(body)
        actions = {
            label: action
            for label, action in actions.items()
            if label in body["questions"]["action"]["criteria"]
        }
        started = time.perf_counter()
        result = _post_json(config, body)
        answer = _validate_choice(result["answers"].get("action", {}), actions)
        label = answer["choice"]
        operation, target = actions[label]
        if target is not None:
            choice = targets[operation][target]["id"]
        else:
            choice = controls[operation]["id"] if operation in controls else operation
        probabilities = answer["probabilities"]
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": answer["confidence"],
            "probabilities": {
                (
                    targets[candidate_operation][candidate_target]["id"]
                    if candidate_target is not None
                    else controls[candidate_operation]["id"]
                    if candidate_operation in controls
                    else candidate_operation
                ): probability
                for candidate_label, probability in probabilities.items()
                for candidate_operation, candidate_target in [actions[candidate_label]]
            },
            "operation_probabilities": {
                candidate_operation: sum(
                    probability
                    for candidate_label, probability in probabilities.items()
                    if actions[candidate_label][0] == candidate_operation
                )
                for candidate_operation in {value[0] for value in actions.values()}
            },
            "target_probabilities": {
                candidate_target: probability
                for candidate_label, probability in probabilities.items()
                if actions[candidate_label][0] == operation
                and (candidate_target := actions[candidate_label][1]) is not None
            },
            "target_confidence": answer["confidence"],
            "raw_answers": result["answers"],
            "model": result["model"],
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms)
                if server_latency_ms is not None else None
            ),
            "request": record_body,
            "model_request": body,
            "joint_action_label": label,
            "stable_flight_state": True,
        }

    return choose
