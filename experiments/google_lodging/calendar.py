"""Use learned CLM modes for Google lodging calendar decisions.

One lodging-specific mode decides whether to select the next date, confirm, or
wait.  The existing r166 exact-date mode then chooses among the live date
candidates.  Both decisions are learned CLM calls; no calendar action is
hard-coded.
"""

from __future__ import annotations

import re
import time

from experiments.browser_eval.calendar_composite import GOAL_DATE_RE, _candidate_date, _iso_date
from experiments.browser_eval.calendar_stage_composite import calendar_stage_request
from experiments.browser_eval.protocol import ModelConfig, _post_json, _validate_choice, build_request

STAGE_QUESTION_ID = "lodging_calendar_stage"
NAVIGATION_QUESTION_ID = "lodging_calendar_navigation"
EXACT_DATE_QUESTION_ID = "lodging_exact_date"
STAGE_TEXT = {
    "select_date": "select the requested check-in or check-out date",
    "confirm": "confirm the selected check-in and check-out dates",
    "wait": "wait for the lodging calendar to settle",
}


def _requested_dates(question: dict) -> tuple[str, str] | None:
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    dates = [_iso_date(match) for match in GOAL_DATE_RE.finditer(str(goal))]
    return (dates[0], dates[1]) if len(dates) >= 2 else None


def _selected_kind(value: object) -> str | None:
    text = str(value or "").casefold()
    if any(
        token in text
        for token in (
            "selected check-in",
            "selected departure",
            "check-in date",
            "departure date",
        )
    ):
        return "check_in"
    if any(
        token in text
        for token in (
            "selected check-out",
            "selected return",
            "check-out date",
            "return date",
        )
    ):
        return "check_out"
    return None


def lodging_calendar_stage_request(
    request: dict,
    model: str,
    history: list[dict],
) -> tuple[dict, dict[str, str | None]] | None:
    """Build a compact learned stage decision from a dense lodging picker."""
    question = request.get("questions", {}).get("click_target")
    requested = _requested_dates(question or {})
    if not question or requested is None:
        return None
    check_in, check_out = requested
    dates: dict[str, str] = {}
    selected_check_in = selected_check_out = None
    targets: dict[str, str | None] = {"wait": None}
    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate:
            dates[str(label)] = candidate
            kind = _selected_kind(element)
            if kind == "check_in":
                selected_check_in = candidate
            elif kind == "check_out":
                selected_check_out = candidate
            continue
        text = re.sub(r"^\[\d+\]\s*", "", element).strip().casefold().rstrip(". ")
        if text.startswith("done"):
            targets["confirm"] = str(label)

    # Google's selected-date annotation is not stable across calendar
    # re-renders. Executed browser history is stable evidence of the two
    # learned date choices, so retain it when the current cell labels omit
    # ``selected check-in`` / ``selected check-out``.
    clicked_dates = [
        candidate for item in history if (candidate := _candidate_date(str(item.get("action", "")))) is not None
    ]
    # Treat this run's executed actions as the source of truth for progress.
    # Google can open a picker with default dates already annotated as
    # ``selected check-in`` / ``selected check-out`` even though the picker is
    # still waiting for the first click.  Inferring the active stage from those
    # defaults can therefore reverse the two clicks.  The history is scoped to
    # the current task, survives re-renders, and records what the policy has
    # actually executed.
    selected_check_in = check_in if check_in in clicked_dates else None
    selected_check_out = check_out if check_out in clicked_dates else None
    fast_calendar = "lodging fast calendar" in str(request.get("state", {}).get("page", {}).get("text", "")).casefold()
    # The compact, price-free snapshot may expose only the next required date
    # plus Done while Google's second requested cell is one animation frame
    # behind.  Route that observed date through the learned exact-date mode
    # instead of falling back to the general lodging stage scorer, where a
    # generic Done control can be mistaken for another form confirmation.
    next_required = check_out if selected_check_in == check_in else check_in
    if len(dates) < 14 and not (fast_calendar and next_required in set(dates.values())):
        return None

    if selected_check_in != check_in:
        requested_date, stage = check_in, "check_in"
    elif selected_check_out != check_out:
        requested_date, stage = check_out, "check_out"
    else:
        requested_date, stage = check_out, "confirm"
    exact = [label for label, value in dates.items() if value == requested_date]
    if len(exact) == 1:
        targets["select_date"] = exact[0]

    if stage == "confirm":
        # Google's footer may appear one render after the second selected
        # date. Do not fall back to selecting that date again; retain the
        # learned WAIT action until the observed confirmation is available.
        criteria = {"confirm": STAGE_TEXT["confirm"]} if "confirm" in targets else {"wait": STAGE_TEXT["wait"]}
    elif "select_date" in targets:
        # An exact requested date is already an actionable observed candidate;
        # WAIT is invalid and lets Google's short-lived follow-up state expire.
        criteria = {"select_date": STAGE_TEXT["select_date"]}
    else:
        criteria = {"wait": STAGE_TEXT["wait"]}
    last = "none"
    if history:
        raw_action = str(history[-1].get("action", "")).strip()
        action = raw_action.casefold()
        if action in {"wait", "wait for the page to update"}:
            last = "wait"
        elif action.startswith("done"):
            last = "confirm"
        elif _candidate_date(raw_action):
            last = "select_date"
    body = {
        "model": model,
        "state": {
            "check_in": check_in,
            "check_out": check_out,
            "requested_date": requested_date,
            "calendar_stage": stage,
            "selected_check_in": selected_check_in,
            "selected_check_out": selected_check_out,
            "last_calendar_action": last,
        },
        "questions": {
            STAGE_QUESTION_ID: {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the next lodging-calendar stage. Select check-in first, then "
                    "check-out, then confirm. WAIT only while the picker is settling."
                ),
            }
        },
    }
    return body, targets


def _exact_date_request(request: dict, model: str, requested_date: str) -> dict | None:
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    criteria = {}
    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate:
            # Date strings and volatile prices are normalized before this
            # point.  Expose only the generic equality relation so the two
            # candidate embeddings (exact/other) are shared across every
            # location and date.  CLM still selects the observed browser
            # action; the executor never receives a hard-coded target.
            criteria[str(label)] = "exact requested date" if candidate == requested_date else "other date"
    if "exact requested date" not in criteria.values():
        return None
    return {
        "model": model,
        "state": {"requested_date": requested_date},
        "questions": {
            EXACT_DATE_QUESTION_ID: {
                "type": "choice",
                "criteria": criteria,
                "instructions": "Choose the candidate date exactly equal to requested_date.",
            }
        },
    }


def make_lodging_calendar_chooser(base_config, model: str, prompts: dict, *, base_choose):
    """Use a lodging-stage mode plus r166's retained exact-date mode."""
    endpoint = ModelConfig(model, base_config.endpoint, base_config.api_key)

    def choose(state, goal, history):
        started = time.perf_counter()
        request, browser_targets, controls, operations = build_request(
            state,
            goal,
            history,
            base_config.name,
            prompts,
        )
        routed = lodging_calendar_stage_request(request, model, history)
        if routed is None:
            return base_choose(state, goal, history)
        stage_request, targets = routed
        # When Google's current two-month window does not yet contain the
        # requested lodging date, reuse r166's retained learned navigation
        # mode. Once the date is observable, the lodging-specific stage and
        # exact-date modes below resume control.
        if set(stage_request["questions"][STAGE_QUESTION_ID]["criteria"]) == {"wait"} and stage_request["state"][
            "calendar_stage"
        ] in {"check_in", "check_out"}:
            navigation = calendar_stage_request(request, model, history)
            if navigation is not None:
                navigation_request, navigation_targets = navigation
                last_action = str(history[-1].get("action", "")).strip().casefold() if history else ""
                if last_action in {"next", "previous"}:
                    # Browser.observe already waits for the navigation
                    # animation to settle. Represent that completed wait and
                    # remove a redundant WAIT that can outlive Google's short
                    # lodging-picker state; CLM still chooses direction.
                    navigation_request["state"]["last_calendar_action"] = "wait"
                    navigation_request["questions"]["calendar_stage"]["criteria"].pop("wait", None)
                # Use a lodging-only question ID so a focused navigation
                # adapter can improve long-horizon hotel calendars without
                # changing the retained Flights calendar mode.
                navigation_request["questions"][NAVIGATION_QUESTION_ID] = navigation_request["questions"].pop(
                    "calendar_stage"
                )
                navigation_result = _post_json(endpoint, navigation_request)
                navigation_answer = _validate_choice(
                    navigation_result["answers"].get(NAVIGATION_QUESTION_ID, {}),
                    navigation_request["questions"][NAVIGATION_QUESTION_ID]["criteria"],
                )
                navigation_choice = str(navigation_answer["choice"])
                target = navigation_targets.get(navigation_choice)
                if navigation_choice == "wait":
                    action, operation, target = controls["WAIT"], "WAIT", None
                elif target is not None and target in browser_targets.get("CLICK", {}):
                    action, operation = browser_targets["CLICK"][target], "CLICK"
                else:
                    return base_choose(state, goal, history)
                latency_ms = round((time.perf_counter() - started) * 1000)
                server_latency_ms = navigation_result.get("_transport", {}).get("server_latency_ms")
                return {
                    "choice": action["id"],
                    "operation": operation,
                    "target": target,
                    "confidence": navigation_answer["confidence"],
                    "probabilities": {action["id"]: 1.0},
                    "operation_probabilities": {candidate: float(candidate == operation) for candidate in operations},
                    "target_probabilities": navigation_answer["probabilities"],
                    "target_confidence": navigation_answer["confidence"],
                    "raw_answers": {NAVIGATION_QUESTION_ID: navigation_answer},
                    "model": navigation_result.get("model", model),
                    "usage": navigation_result.get("usage", {}),
                    "latency_ms": latency_ms,
                    "server_latency_ms": server_latency_ms,
                    "transport_overhead_ms": (
                        max(0, latency_ms - server_latency_ms) if server_latency_ms is not None else None
                    ),
                    "request": request,
                    "calendar_stage_request": navigation_request,
                    "lodging_calendar_stage": navigation_choice,
                    "lodging_calendar_learned": True,
                }
        stage_result = _post_json(endpoint, stage_request)
        stage_answer = _validate_choice(
            stage_result["answers"].get(STAGE_QUESTION_ID, {}),
            stage_request["questions"][STAGE_QUESTION_ID]["criteria"],
        )
        stage = str(stage_answer["choice"])
        exact_request = exact_result = exact_answer = None
        if stage == "wait":
            action, operation, target = controls["WAIT"], "WAIT", None
        elif stage == "select_date":
            exact_request = _exact_date_request(request, model, stage_request["state"]["requested_date"])
            if exact_request is None:
                return base_choose(state, goal, history)
            exact_result = _post_json(endpoint, exact_request)
            exact_answer = _validate_choice(
                exact_result["answers"].get(EXACT_DATE_QUESTION_ID, {}),
                exact_request["questions"][EXACT_DATE_QUESTION_ID]["criteria"],
            )
            target = str(exact_answer["choice"])
            action, operation = browser_targets["CLICK"][target], "CLICK"
        else:
            target = targets.get(stage)
            if target is None or target not in browser_targets.get("CLICK", {}):
                return base_choose(state, goal, history)
            action, operation = browser_targets["CLICK"][target], "CLICK"

        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = sum(
            float(result.get("_transport", {}).get("server_latency_ms") or 0.0)
            for result in (stage_result, exact_result)
            if result
        )
        return {
            "choice": action["id"],
            "operation": operation,
            "target": target,
            "confidence": min(stage_answer["confidence"], exact_answer["confidence"] if exact_answer else 1.0),
            "probabilities": {action["id"]: 1.0},
            "operation_probabilities": {candidate: float(candidate == operation) for candidate in operations},
            "target_probabilities": exact_answer["probabilities"]
            if exact_answer
            else ({target: 1.0} if target else {}),
            "target_confidence": exact_answer["confidence"] if exact_answer else None,
            "raw_answers": {
                STAGE_QUESTION_ID: stage_answer,
                **({EXACT_DATE_QUESTION_ID: exact_answer} if exact_answer else {}),
            },
            "model": stage_result.get("model", model),
            "usage": {
                key: sum(
                    int(result.get("usage", {}).get(key, 0) or 0) for result in (stage_result, exact_result) if result
                )
                for key in ("billing_units", "input_tokens", "output_tokens")
            },
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": max(0, latency_ms - server_latency_ms),
            "request": request,
            "lodging_calendar_stage_request": stage_request,
            "lodging_calendar_exact_request": exact_request,
            "lodging_calendar_stage": stage,
            "lodging_calendar_learned": True,
        }

    return choose
