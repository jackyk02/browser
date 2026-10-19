"""Route dense Google Flights calendars to one learned calendar-action head."""

from __future__ import annotations

import re
import time

from .calendar_composite import (
    CANDIDATE_DATE_RE,
    GOAL_DATE_RE,
    _date_is_visibly_rendered,
    _iso_date,
    _visible_calendar_months,
)
from .protocol import ModelConfig, _post_json, _validate_choice, build_request

ACTION_TEXT = {
    "next_month": "move the calendar to later dates",
    "previous_month": "move the calendar to earlier dates",
    "confirm": "confirm the selected requested date",
    "wait": "wait for the calendar animation to settle",
}


def _month_bucket(value: str) -> str:
    return f"{value[:7]}-01"


def calendar_action_request(
    request: dict,
    model: str,
    history: list[dict],
) -> tuple[dict, dict[str, str | None]] | None:
    """Build one compact choice over calendar controls and visible dates."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested_match = GOAL_DATE_RE.search(goal)
    if not requested_match:
        return None
    requested = _iso_date(requested_match)
    visible_months = _visible_calendar_months(request)
    criteria: dict[str, str] = {}
    targets: dict[str, str | None] = {"wait": None}
    dates: list[str] = []
    selected = None

    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate_match = CANDIDATE_DATE_RE.search(element)
        if candidate_match and _date_is_visibly_rendered(candidate_match, visible_months):
            candidate = _iso_date(candidate_match)
            key = f"date:{candidate}"
            criteria[key] = f"select date {candidate}"
            targets[key] = str(label)
            dates.append(candidate)
            if "departure date" in element.casefold():
                selected = candidate
            continue
        text = re.sub(r"^\[\d+\]\s*", "", element).strip().casefold()
        if text == "next":
            criteria["next_month"] = ACTION_TEXT["next_month"]
            targets["next_month"] = str(label)
        elif text == "previous":
            criteria["previous_month"] = ACTION_TEXT["previous_month"]
            targets["previous_month"] = str(label)
        elif text.startswith("done"):
            criteria["confirm"] = ACTION_TEXT["confirm"]
            targets["confirm"] = str(label)

    if len(dates) < 14:
        return None
    criteria["wait"] = ACTION_TEXT["wait"]
    last = "none"
    if history:
        action = str(history[-1].get("action", "")).strip().casefold()
        if action == "next":
            last = "next_month"
        elif action == "previous":
            last = "previous_month"
        elif action in {"wait", "wait for the page to update"}:
            last = "wait"
        elif action.startswith("done"):
            last = "confirm"

    body = {
        "model": model,
        "state": {
            "requested_date": requested,
            "visible_month_min": _month_bucket(min(dates)),
            "visible_month_max": _month_bucket(max(dates)),
            "selected_date": selected,
            "last_calendar_action": last,
        },
        "questions": {
            "calendar_action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the single next calendar action needed to reach requested_date. "
                    "After navigation or confirmation, wait once if the calendar is still settling."
                ),
            }
        },
    }
    return body, targets


def make_calendar_action_composite_chooser(
    base_config: ModelConfig,
    calendar_model: str,
    prompts: dict[str, str],
    *,
    base_choose,
):
    """Use one learned calendar head and one general head for everything else."""

    def choose(state, goal, history):
        started = time.perf_counter()
        request, browser_targets, controls, operations = build_request(
            state, goal, history, base_config.name, prompts,
        )
        routed = calendar_action_request(request, calendar_model, history)
        if routed is None:
            return base_choose(state, goal, history)
        calendar_request, targets = routed
        result = _post_json(
            ModelConfig(calendar_model, base_config.endpoint, base_config.api_key),
            calendar_request,
        )
        answer = _validate_choice(
            result["answers"].get("calendar_action", {}),
            calendar_request["questions"]["calendar_action"]["criteria"],
        )
        calendar_choice = str(answer["choice"])
        target = targets[calendar_choice]
        if calendar_choice == "wait":
            action = controls["WAIT"]
            operation = "WAIT"
        else:
            action = browser_targets["CLICK"][target]
            operation = "CLICK"
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
        return {
            "choice": action["id"],
            "operation": operation,
            "target": target,
            "confidence": answer["confidence"],
            "probabilities": {action["id"]: 1.0},
            "operation_probabilities": {
                candidate: float(candidate == operation) for candidate in operations
            },
            "target_probabilities": answer["probabilities"],
            "target_confidence": answer["confidence"],
            "raw_answers": {"calendar_action": answer},
            "model": result.get("model", calendar_model),
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms)
                if server_latency_ms is not None else None
            ),
            "request": request,
            "calendar_action_request": calendar_request,
            "calendar_action": calendar_choice,
            "calendar_action_model": result.get("model", calendar_model),
            "calendar_preempted_base": True,
        }

    return choose
