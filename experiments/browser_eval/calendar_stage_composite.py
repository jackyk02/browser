"""Preempt dense calendars with compact learned stage and exact-date CLM heads."""

from __future__ import annotations

import re
import time

from .calendar_composite import (
    _candidate_date,
    _candidate_date_is_visibly_rendered,
    _is_departure_date,
    _is_return_date,
    _requested_calendar_date,
    _visible_calendar_months,
    calendar_specialist_request,
)
from .protocol import ModelConfig, _post_json, _validate_choice, build_request

STAGE_TEXT = {
    "select_date": "select the requested date that is visible",
    "next_month": "move the calendar to later dates",
    "previous_month": "move the calendar to earlier dates",
    "confirm": "confirm the selected requested date",
    "wait": "wait for the calendar animation to settle",
}


def _month_bucket(value: str) -> str:
    """Collapse animation-dependent calendar edges to a stable month key."""
    return f"{value[:7]}-01"


def calendar_stage_request(
    request: dict,
    stage_model: str,
    history: list[dict],
    *,
    abstract_state: bool = False,
) -> tuple[dict, dict[str, str | None]] | None:
    """Create a five-way semantic stage choice for a real dense calendar."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    requested = _requested_calendar_date(question)
    if requested is None:
        return None
    visible_months = _visible_calendar_months(request)

    dates: dict[str, str] = {}
    selected = None
    has_selected_calendar_cell = False
    stage_targets: dict[str, str | None] = {"wait": None}
    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate and _candidate_date_is_visibly_rendered(
            element, candidate, visible_months,
        ):
            dates[str(label)] = candidate
            has_selected_calendar_cell |= (
                _is_departure_date(element) or _is_return_date(element)
            )
            if candidate == requested and (
                _is_departure_date(element) or _is_return_date(element)
            ):
                selected = candidate
            continue
        text = re.sub(r"^\[\d+\]\s*", "", element).strip().casefold()
        if text == "next":
            stage_targets["next_month"] = str(label)
        elif text == "previous":
            stage_targets["previous_month"] = str(label)
        elif text.startswith("done"):
            stage_targets["confirm"] = str(label)

    # Before selection, a dense grid prevents date-like links elsewhere from
    # activating the calendar router. After departure selection Google hides
    # earlier days, so a legitimate return-date view can contain fewer than
    # fourteen visible cells. The selected-cell marker is then the stronger
    # proof that this is still the open calendar.
    if len(dates) < 14 and not has_selected_calendar_cell:
        return None
    exact = [label for label, value in dates.items() if value == requested]
    if len(exact) == 1 and selected != requested:
        stage_targets["select_date"] = exact[0]

    last = "none"
    if history:
        raw_action = str(history[-1].get("action", "")).strip()
        action = raw_action.casefold()
        if action == "next":
            last = "next_month"
        elif action == "previous":
            last = "previous_month"
        elif action == "wait for the page to update" or action == "wait":
            last = "wait"
        elif action.startswith("done"):
            last = "confirm"
        elif _candidate_date(raw_action) is not None:
            last = "select_date"

    criteria = {
        stage: STAGE_TEXT[stage]
        for stage in STAGE_TEXT
        if stage in stage_targets
    }
    minimum = min(dates.values())
    maximum = max(dates.values())
    if len(exact) == 1:
        requested_position = "visible"
    elif requested < minimum:
        requested_position = "before_visible_range"
    else:
        requested_position = "after_visible_range"
    if abstract_state:
        stage_state = {
            # Stage selection only needs the requested date's relation to the
            # observed grid.  This avoids brittle arithmetic over unseen date
            # strings and makes these route-independent states reusable.
            "requested_date_position": requested_position,
            "requested_date_selected": selected == requested,
            "last_calendar_action": last,
        }
    else:
        stage_state = {
            "requested_date": requested,
            "visible_date_min": _month_bucket(minimum),
            "visible_date_max": _month_bucket(maximum),
            "selected_date": selected,
            "last_calendar_action": last,
        }
    body = {
        "model": stage_model,
        "state": stage_state,
        "questions": {
            "calendar_stage": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the next calendar stage needed to reach requested_date. "
                    "After a navigation click, wait once for the calendar to settle."
                ),
            }
        },
    }
    return body, stage_targets


def _usage_sum(*rows: dict) -> dict:
    return {
        "billing_units": sum(int(row.get("billing_units", 0) or 0) for row in rows),
        "input_tokens": sum(int(row.get("input_tokens", 0) or 0) for row in rows),
        "output_tokens": sum(int(row.get("output_tokens", 0) or 0) for row in rows),
    }


def make_calendar_stage_composite_chooser(
    base_config: ModelConfig,
    stage_model: str,
    date_model: str,
    prompts: dict[str, str],
    *,
    base_choose,
):
    """Use learned compact calendar decisions before the general browser policy."""

    def choose(state, goal, history):
        started = time.perf_counter()
        request, targets, controls, operations = build_request(
            state, goal, history, base_config.name, prompts,
        )
        routed = calendar_stage_request(request, stage_model, history)
        if routed is None:
            return base_choose(state, goal, history)
        stage_request, stage_targets = routed
        endpoint = ModelConfig(stage_model, base_config.endpoint, base_config.api_key)
        stage_result = _post_json(endpoint, stage_request)
        stage_answer = _validate_choice(
            stage_result["answers"].get("calendar_stage", {}),
            stage_request["questions"]["calendar_stage"]["criteria"],
        )
        stage = str(stage_answer["choice"])
        date_answer = None
        date_result = None

        if stage == "wait":
            action = controls["WAIT"]
            operation = "WAIT"
            target = None
        elif stage == "select_date":
            specialist_request = calendar_specialist_request(request, date_model)
            if specialist_request is None:
                return base_choose(state, goal, history)
            date_result = _post_json(
                ModelConfig(date_model, base_config.endpoint, base_config.api_key),
                specialist_request,
            )
            date_answer = _validate_choice(
                date_result["answers"].get("click_target", {}),
                specialist_request["questions"]["click_target"]["criteria"],
            )
            target = str(date_answer["choice"])
            action = targets["CLICK"][target]
            operation = "CLICK"
        else:
            target = stage_targets.get(stage)
            if target is None or target not in targets.get("CLICK", {}):
                return base_choose(state, goal, history)
            action = targets["CLICK"][target]
            operation = "CLICK"

        latency_ms = round((time.perf_counter() - started) * 1000)
        stage_server = stage_result.get("_transport", {}).get("server_latency_ms") or 0.0
        date_server = (
            date_result.get("_transport", {}).get("server_latency_ms") or 0.0
            if date_result else 0.0
        )
        operation_probabilities = {
            candidate: float(candidate == operation) for candidate in operations
        }
        if date_answer:
            target_probabilities = date_answer["probabilities"]
        elif target is not None:
            target_probabilities = {str(target): 1.0}
        else:
            target_probabilities = {}
        usage = _usage_sum(
            stage_result.get("usage", {}),
            date_result.get("usage", {}) if date_result else {},
        )
        return {
            "choice": action["id"],
            "operation": operation,
            "target": target,
            "confidence": min(
                stage_answer["confidence"],
                date_answer["confidence"] if date_answer else 1.0,
            ),
            "probabilities": {action["id"]: 1.0},
            "operation_probabilities": operation_probabilities,
            "target_probabilities": target_probabilities,
            "target_confidence": date_answer["confidence"] if date_answer else None,
            "raw_answers": {
                "calendar_stage": stage_answer,
                **({"click_target": date_answer} if date_answer else {}),
            },
            "model": (
                f"{stage_result.get('model', stage_model)}+"
                f"{date_result.get('model', date_model)}"
                if date_result else stage_result.get("model", stage_model)
            ),
            "usage": usage,
            "latency_ms": latency_ms,
            "server_latency_ms": stage_server + date_server,
            "transport_overhead_ms": max(0, latency_ms - stage_server - date_server),
            "request": request,
            "calendar_stage_request": stage_request,
            "calendar_stage": stage,
            "calendar_stage_model": stage_result.get("model", stage_model),
            "calendar_specialist_used": date_answer is not None,
            "calendar_specialist_model": (
                date_result.get("model", date_model) if date_result else None
            ),
            "calendar_preempted_base": True,
        }

    return choose
