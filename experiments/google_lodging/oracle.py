"""Deterministic expert used only to collect verified lodging demonstrations."""

from __future__ import annotations

import re
import time
from datetime import date

from experiments.browser_eval.calendar_composite import _candidate_date
from experiments.browser_eval.joint_action import joint_request
from experiments.browser_eval.protocol import build_request

from .prompts import LODGING_PROMPTS
from .state import normalize_lodging_body


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _location_ready(page: dict, task: dict) -> bool:
    wanted = _fold(task["location"].split(",", 1)[0])
    return any(
        action.get("kind") == "fill"
        and "search for places" in _fold(action.get("label"))
        and wanted in _fold(action.get("value"))
        for action in page.get("actions", [])
    )


def _history_dates(history: list[dict]) -> set[str]:
    return {value for row in history if (value := _candidate_date(str(row.get("action", "")))) is not None}


def _date_field_ready(page: dict, label: str, expected: str) -> bool:
    wanted = date.fromisoformat(expected)
    markers = {
        _fold(f"{wanted:%a, %b} {wanted.day}"),
        _fold(f"{wanted:%b} {wanted.day}"),
        _fold(f"{wanted:%B} {wanted.day}"),
    }
    return any(
        action.get("kind") == "fill"
        and str(action.get("label", "")).strip() == label
        and any(marker in _fold(action.get("value")) for marker in markers)
        for action in page.get("actions", [])
    )


def _recent_calendar_dates(history: list[dict]) -> set[str]:
    start = 0
    for index, row in enumerate(history):
        if _fold(row.get("action")) in {"open check-in", "open check-out"}:
            start = index + 1
    return _history_dates(history[start:])


def _traveler_count(page: dict, history: list[dict]) -> int:
    for action in page.get("actions", []):
        match = re.search(
            r"Current number of travelers is\s+(\d+)",
            str(action.get("label", "")),
            re.IGNORECASE,
        )
        if match:
            return int(match.group(1))
    return 2 + sum(
        1 if _fold(row.get("action")) == "add adult" else -1 if _fold(row.get("action")) == "remove adult" else 0
        for row in history
    )


def _matching_option(page: dict, task: dict) -> dict | None:
    city = _fold(task["location"].replace(",", ""))
    wanted_kind = "hotels" if task["surface"] == "hotels" else "rentals"
    options = [action for action in page.get("actions", []) if action.get("role") == "option"]
    exact = [
        action
        for action in options
        if _fold(action.get("label")).startswith(city) and wanted_kind in _fold(action.get("label"))
    ]
    if exact:
        return exact[0]
    # Google's search suggestions are live and some cities do not expose a
    # literal "rentals" query.  In that case prefer the closest lodging query
    # that preserves the requested city instead of waiting forever for a label
    # that will never arrive.
    if task["surface"] == "vacation_rentals":
        for fallback in ("places to stay", "condos", "apartments"):
            candidate = next(
                (
                    action
                    for action in options
                    if _fold(action.get("label")).startswith(city) and fallback in _fold(action.get("label"))
                ),
                None,
            )
            if candidate is not None:
                return candidate
        # Some live suggestion lists contain only a generic same-city lodging
        # query (often phrased as "<city> hotels").  Choosing that query still
        # applies the location while Google retains the Vacation Rentals
        # surface; named properties are avoided by requiring the city prefix.
        return next(
            (action for action in options if _fold(action.get("label")).startswith(city)),
            None,
        )
    return None


def _choose_raw_action(page: dict, task: dict, history: list[dict], verification: dict) -> tuple[dict | None, str]:
    actions = page.get("actions", [])
    dates = {
        action["id"]: candidate
        for action in actions
        if (candidate := _candidate_date(str(action.get("label", "")))) is not None
    }
    if dates:
        selected = _recent_calendar_dates(history)
        check_in, check_out = task["check_in"], task["check_out"]
        check_in_ready = _date_field_ready(page, "Check-in", check_in)
        check_out_ready = _date_field_ready(page, "Check-out", check_out)
        requested = check_out if check_in_ready or check_in in selected else check_in
        if (check_in_ready or check_in in selected) and (check_out_ready or check_out in selected):
            done = next((action for action in actions if _fold(action.get("label")) == "done"), None)
            if done:
                return done, "confirm_calendar"
            return next(
                (action for action in actions if action.get("kind") == "wait"),
                None,
            ), "wait_for_calendar_close"
        exact = next((action for action in actions if dates.get(action["id"]) == requested), None)
        if exact is not None:
            return exact, "select_exact_date"
        visible = sorted(dates.values())
        direction = "next" if requested > visible[-1] else "previous"
        control = next(
            (action for action in actions if _fold(action.get("label")) == direction),
            None,
        )
        if control:
            return control, f"calendar_{direction}"
        return next((action for action in actions if action.get("kind") == "wait"), None), "wait_calendar"

    guest_menu = any(_fold(action.get("label")) in {"add adult", "remove adult"} for action in actions)
    if guest_menu:
        current = _traveler_count(page, history)
        if current < task["adults"]:
            return next(action for action in actions if _fold(action.get("label")) == "add adult"), "add_adult"
        if current > task["adults"]:
            return next(action for action in actions if _fold(action.get("label")) == "remove adult"), "remove_adult"
        return next(action for action in actions if _fold(action.get("label")) == "done"), "confirm_guests"

    option = _matching_option(page, task)
    if option is not None:
        return option, "select_location_option"
    if not _location_ready(page, task):
        location = next(
            (
                action
                for action in actions
                if action.get("kind") == "fill" and "search for places" in _fold(action.get("label"))
            ),
            None,
        )
        if location is not None:
            value = _fold(location.get("value"))
            if value == _fold(task["location"]):
                wait = next((action for action in actions if action.get("kind") == "wait"), None)
                return wait, "wait_for_location_options"
            return location, "type_location"

    if not _date_field_ready(page, "Check-in", task["check_in"]):
        open_checkin = next(
            (action for action in actions if _fold(action.get("label")) == "open check-in"),
            None,
        )
        if open_checkin:
            return open_checkin, "open_checkin"
    if not _date_field_ready(page, "Check-out", task["check_out"]):
        open_checkout = next(
            (action for action in actions if _fold(action.get("label")) == "open check-out"),
            None,
        )
        if open_checkout:
            return open_checkout, "open_checkout"

    current = _traveler_count(page, history)
    if current != task["adults"]:
        travelers = next(
            (action for action in actions if "current number of travelers" in _fold(action.get("label"))),
            None,
        )
        if travelers:
            return travelers, "open_guests"

    if verification["passed"]:
        return None, "done"
    return next((action for action in actions if action.get("kind") == "wait"), None), "wait_results"


def make_oracle_chooser(task: dict, verify):
    """Return an executable expert whose choices are exported as CLM rows."""

    def choose(state, goal, history):
        started = time.perf_counter()
        verification = verify(state, task, history)
        action, reason = _choose_raw_action(state, task, history, verification)
        request, targets, controls, operations = build_request(
            state,
            goal,
            history,
            "lodging-oracle",
            LODGING_PROMPTS,
        )
        body, actions = joint_request(request, "lodging-oracle")
        record_body = normalize_lodging_body(body, task["surface"], retain_indices=True)
        model_body = normalize_lodging_body(body, task["surface"])
        question_id = next(iter(model_body["questions"]))
        valid = model_body["questions"][question_id]["criteria"]
        actions = {label: value for label, value in actions.items() if label in valid}

        if action is None:
            operation, target, choice = "DONE", None, "DONE"
        else:
            operation = {
                "click": "CLICK",
                "fill": "TYPE_TEXT",
                "select": "SELECT",
                "wait": "WAIT",
                "scroll": "SCROLL_DOWN" if action.get("delta", 0) > 0 else "SCROLL_UP",
            }[action["kind"]]
            if operation in targets:
                target = next(
                    label for label, candidate in targets[operation].items() if candidate["id"] == action["id"]
                )
            else:
                target = None
            choice = action["id"]

        joint_label = next(
            (label for label, value in actions.items() if value == (operation, target)),
            operation,
        )
        if joint_label not in valid:
            raise ValueError(f"Oracle choice {joint_label} was removed by normalization")
        latency_ms = round((time.perf_counter() - started) * 1000)
        probability_ids = (
            [candidate["id"] for group in targets.values() for candidate in group.values()]
            + [candidate["id"] for candidate in controls.values()]
            + ["DONE", "BLOCKED"]
        )
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": 1.0,
            "probabilities": {label: float(label == choice) for label in probability_ids},
            "operation_probabilities": {label: float(label == operation) for label in operations},
            "target_probabilities": {label: float(label == target) for label in targets.get(operation, {})},
            "target_confidence": 1.0 if target else None,
            "raw_answers": {
                question_id: {
                    "choice": joint_label,
                    "probabilities": {label: float(label == joint_label) for label in valid},
                    "confidence": 1.0,
                }
            },
            "model": "verified-lodging-oracle",
            "usage": {},
            "latency_ms": latency_ms,
            "server_latency_ms": 0.0,
            "transport_overhead_ms": latency_ms,
            "request": record_body,
            "model_request": model_body,
            "joint_action_label": joint_label,
            "oracle_reason": reason,
        }

    return choose
