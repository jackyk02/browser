"""Route exact calendar-cell choices to a compact CLM specialist.

The general CLM still chooses the browser operation and every non-calendar
target.  When an exact requested date is visible among the click candidates,
the specialist receives only the normalized requested date and visible dates.
"""

from __future__ import annotations

import re
import time
from datetime import datetime

from .protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    action_space,
    build_request,
    make_chooser,
)

GOAL_DATE_RE = re.compile(
    r"\bon (?P<month>January|February|March|April|May|June|July|August|"
    r"September|October|November|December) (?P<day>\d{1,2}), (?P<year>\d{4})\b"
)
CANDIDATE_DATE_RE = re.compile(
    r"(?:\[\d+\]\s*)?(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s*"
    r"(?P<month>January|February|March|April|May|June|July|August|"
    r"September|October|November|December) (?P<day>\d{1,2}), (?P<year>\d{4})\b"
)
ISO_CANDIDATE_DATE_RE = re.compile(r"\bdate\s+(?P<iso>\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)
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
MONTH_HEADING_RE = re.compile(
    r"^(?P<month>" + "|".join(sorted(MONTH_NAMES)) + r")(?:\s+\d{4})?$"
)


def _iso_date(match: re.Match[str]) -> str:
    value = f"{match.group('month')} {match.group('day')}, {match.group('year')}"
    return datetime.strptime(value, "%B %d, %Y").date().isoformat()


def _candidate_date(value: str) -> str | None:
    """Read either a raw Google date label or the stable cached label."""
    normalized = ISO_CANDIDATE_DATE_RE.search(value)
    if normalized is not None:
        return normalized.group("iso")
    raw = CANDIDATE_DATE_RE.search(value)
    return _iso_date(raw) if raw is not None else None


def _candidate_date_is_visibly_rendered(
    value: str,
    candidate: str,
    visible_months: set[str],
) -> bool:
    """Apply the same visibility guard to raw and normalized date labels."""
    if not visible_months:
        return True
    raw = CANDIDATE_DATE_RE.search(value)
    if raw is not None:
        return raw.group("month") in visible_months
    return datetime.fromisoformat(candidate).strftime("%B") in visible_months


def _is_departure_date(value: str) -> bool:
    folded = value.casefold()
    return "departure date" in folded or "selected departure" in folded


def _is_return_date(value: str) -> bool:
    folded = value.casefold()
    return "return date" in folded or "selected return" in folded


def _requested_calendar_date(question: dict) -> str | None:
    """Return the departure or return date currently needed by the picker.

    One-way goals contain one date. Round-trip goals contain departure and
    return dates in that order. Google marks already selected cells as
    ``departure date`` and ``return date``, which lets the representation move
    to the return-date objective without prescribing a browser action.
    """
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested = [_iso_date(match) for match in GOAL_DATE_RE.finditer(goal)]
    if not requested:
        return None
    if len(requested) == 1:
        return requested[0]

    selected_departure = None
    selected_return = None
    for description in question.get("criteria", {}).values():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate is None:
            continue
        if _is_departure_date(element):
            selected_departure = candidate
        if _is_return_date(element):
            selected_return = candidate

    departure, returning = requested[:2]
    if selected_departure != departure:
        return departure
    if selected_return != returning:
        return returning
    return returning


def _visible_calendar_months(request: dict) -> set[str]:
    """Return month headings rendered in the open Google Flights picker.

    Google's accessibility tree can include calendar cells from the next
    off-screen month.  Those cells are valid AX actions but clicking them does
    nothing until the calendar has been advanced.  The rendered page text
    contains the visible month headings, so use it to exclude those stale or
    off-screen candidates.  Synthetic/offline requests without page text keep
    the previous behavior.
    """
    page_text = request.get("state", {}).get("page", {}).get("text", "")
    months = set()
    for line in str(page_text).splitlines():
        match = MONTH_HEADING_RE.fullmatch(line.strip())
        if match is not None:
            months.add(match.group("month"))
    return months


def _date_is_visibly_rendered(match: re.Match[str], visible_months: set[str]) -> bool:
    return not visible_months or match.group("month") in visible_months


def calendar_specialist_request(request: dict, specialist_model: str) -> dict | None:
    """Build a compact request when the requested date is currently clickable."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    requested = _requested_calendar_date(question)
    if requested is None:
        return None
    visible_months = _visible_calendar_months(request)
    criteria = {}
    requested_is_already_selected = False
    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate and _candidate_date_is_visibly_rendered(
            element, candidate, visible_months,
        ):
            criteria[str(label)] = f"date: {candidate}"
            requested_is_already_selected |= (
                candidate == requested
                and (_is_departure_date(element) or _is_return_date(element))
            )
    if (
        not criteria
        or f"date: {requested}" not in criteria.values()
        or requested_is_already_selected
    ):
        return None
    return {
        "model": specialist_model,
        "state": {"requested_date": requested},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": criteria,
                "instructions": "Choose the candidate date exactly equal to requested_date.",
            }
        },
    }


def exact_date_answer(request: dict) -> dict:
    """Return a one-hot answer for the candidate exactly matching requested_date."""
    requested = f"date: {request['state']['requested_date']}"
    criteria = request["questions"]["click_target"]["criteria"]
    matches = [label for label, value in criteria.items() if value == requested]
    if len(matches) != 1:
        raise ValueError(f"Expected one exact calendar match for {requested}, found {matches}")
    choice = matches[0]
    return {
        "choice": choice,
        "probabilities": {label: float(label == choice) for label in criteria},
        "confidence": 1.0,
    }


def _calendar_controller_target(request: dict) -> tuple[str, str] | None:
    """Return a provably correct calendar target and reason, when one exists."""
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

    dates: dict[str, str] = {}
    selected = None
    next_target = previous_target = confirm_target = None
    for label, description in question.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(element)
        if candidate and _candidate_date_is_visibly_rendered(
            element, candidate, visible_months,
        ):
            dates[str(label)] = candidate
            if _is_departure_date(element):
                selected = candidate
            continue
        text = re.sub(r"^\[\d+\]\s*", "", element).strip().casefold()
        if text == "next":
            next_target = str(label)
        elif text == "previous":
            previous_target = str(label)
        elif text.startswith("done"):
            confirm_target = str(label)

    # A handful of date-like links elsewhere on the page should not activate a
    # calendar controller.  A real Google Flights picker exposes a dense grid.
    if len(dates) < 14:
        return None
    if selected == requested and confirm_target:
        return confirm_target, "confirm"
    exact = [label for label, candidate in dates.items() if candidate == requested]
    if len(exact) == 1 and selected != requested:
        return exact[0], "exact_date"
    visible = sorted(dates.values())
    if requested > visible[-1] and next_target:
        return next_target, "next_month"
    if requested < visible[0] and previous_target:
        return previous_target, "previous_month"
    return None


def _controller_decision(
    state: dict,
    goal: str,
    history: list[dict],
    config: ModelConfig,
    prompts: dict[str, str],
) -> dict | None:
    """Choose deterministic calendar navigation without calling the model."""
    started = time.perf_counter()
    request, targets, controls, operations = build_request(
        state, goal, history, config.name, prompts,
    )
    routed = _calendar_controller_target(request)
    if routed is None:
        return None
    target, reason = routed
    if history and reason in {"next_month", "previous_month"}:
        previous = str(history[-1].get("action", "")).strip().casefold()
        expected = "next" if reason == "next_month" else "previous"
        wait = controls.get("WAIT")
        if previous == expected and wait is not None:
            # Google animates the calendar after navigation. An immediate
            # second click can hit a moving/stale arrow and advance only a few
            # days at a time. Insert one ordinary harness WAIT (100 ms), then
            # re-observe before deciding whether another month is needed.
            operation_probabilities = {
                operation: float(operation == "WAIT") for operation in operations
            }
            return {
                "choice": wait["id"],
                "operation": "WAIT",
                "target": None,
                "confidence": 1.0,
                "probabilities": {wait["id"]: 1.0},
                "operation_probabilities": operation_probabilities,
                "target_probabilities": {},
                "target_confidence": None,
                "raw_answers": {
                    "operation": {
                        "choice": "WAIT",
                        "probabilities": operation_probabilities,
                        "confidence": 1.0,
                    },
                },
                "model": "exact-calendar-controller",
                "usage": {"input_tokens": 0, "output_tokens": 0},
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "server_latency_ms": 0.0,
                "transport_overhead_ms": 0.0,
                "request": request,
                "calendar_base_target": None,
                "calendar_base_choice": None,
                "calendar_specialist_used": True,
                "calendar_specialist_reason": "settle_after_navigation",
                "calendar_specialist_model": "exact-calendar-controller",
                "calendar_preempted_base": True,
            }
    if reason == "confirm" and history:
        previous = str(history[-1].get("action", "")).strip().casefold()
        if previous.startswith("done"):
            # Google may leave the picker DOM visible for one observation after
            # Done.  Let the general policy choose Search instead of repeatedly
            # clicking a confirmation that did not change the page fingerprint.
            return None
    action = targets.get("CLICK", {}).get(target)
    if action is None:
        return None
    operation_probabilities = {
        operation: float(operation == "CLICK") for operation in operations
    }
    target_probabilities = {
        label: float(label == target) for label in targets["CLICK"]
    }
    return {
        "choice": action["id"],
        "operation": "CLICK",
        "target": target,
        "confidence": 1.0,
        "probabilities": {
            candidate["id"]: target_probabilities[label]
            for label, candidate in targets["CLICK"].items()
        },
        "operation_probabilities": operation_probabilities,
        "target_probabilities": target_probabilities,
        "target_confidence": 1.0,
        "raw_answers": {
            "operation": {
                "choice": "CLICK",
                "probabilities": operation_probabilities,
                "confidence": 1.0,
            },
            "click_target": {
                "choice": target,
                "probabilities": target_probabilities,
                "confidence": 1.0,
            },
        },
        "model": "exact-calendar-controller",
        "usage": {"input_tokens": 0, "output_tokens": 0},
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "server_latency_ms": 0.0,
        "transport_overhead_ms": 0.0,
        "request": request,
        "calendar_base_target": None,
        "calendar_base_choice": None,
        "calendar_specialist_used": True,
        "calendar_specialist_reason": reason,
        "calendar_specialist_model": "exact-calendar-controller",
        "calendar_preempted_base": True,
    }


def make_exact_calendar_controller_chooser(
    base_choose,
    config: ModelConfig,
    prompts: dict[str, str],
):
    """Preempt any provider only when calendar progress is provably exact."""

    def choose(state, goal, history):
        controlled = _controller_decision(state, goal, history, config, prompts)
        return controlled if controlled is not None else base_choose(state, goal, history)

    return choose


def make_calendar_composite_chooser(
    base_config: ModelConfig,
    specialist_model: str,
    prompts: dict[str, str],
    *,
    preemptive: bool = False,
    base_choose=None,
):
    """Use the general CLM plus a calendar specialist or exact controller.

    With ``preemptive=True`` and the exact controller, deterministic calendar
    navigation runs before the model.  All ambiguous and non-calendar states
    continue through the unchanged general policy.
    """
    base_choose = base_choose or make_chooser(base_config, prompts)

    def choose(state, goal, history):
        if preemptive and specialist_model == "exact":
            controlled = _controller_decision(state, goal, history, base_config, prompts)
            if controlled is not None:
                return controlled
        if preemptive and specialist_model != "exact":
            started = time.perf_counter()
            request, targets, _, operations = build_request(
                state, goal, history, base_config.name, prompts,
            )
            specialist_request = calendar_specialist_request(request, specialist_model)
            if specialist_request is not None:
                result = _post_json(
                    ModelConfig(
                        name=specialist_model,
                        endpoint=base_config.endpoint,
                        api_key=base_config.api_key,
                    ),
                    specialist_request,
                )
                criteria = specialist_request["questions"]["click_target"]["criteria"]
                answer = _validate_choice(result["answers"].get("click_target", {}), criteria)
                target = str(answer["choice"])
                action = targets["CLICK"][target]
                latency_ms = round((time.perf_counter() - started) * 1000)
                server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
                operation_probabilities = {
                    operation: float(operation == "CLICK") for operation in operations
                }
                target_probabilities = answer["probabilities"]
                return {
                    "choice": action["id"],
                    "operation": "CLICK",
                    "target": target,
                    "confidence": answer["confidence"],
                    "probabilities": {
                        candidate["id"]: target_probabilities[label]
                        for label, candidate in targets["CLICK"].items()
                        if label in target_probabilities
                    },
                    "operation_probabilities": operation_probabilities,
                    "target_probabilities": target_probabilities,
                    "target_confidence": answer["confidence"],
                    "raw_answers": {
                        "operation": {
                            "choice": "CLICK",
                            "probabilities": operation_probabilities,
                            "confidence": 1.0,
                        },
                        "click_target": answer,
                    },
                    "model": result.get("model", specialist_model),
                    "usage": result.get("usage", {}),
                    "latency_ms": latency_ms,
                    "server_latency_ms": server_latency_ms,
                    "transport_overhead_ms": (
                        max(0, latency_ms - server_latency_ms)
                        if server_latency_ms is not None else None
                    ),
                    "request": request,
                    "calendar_base_target": None,
                    "calendar_base_choice": None,
                    "calendar_preempted_base": True,
                    "calendar_specialist_used": True,
                    "calendar_specialist_request": specialist_request,
                    "calendar_specialist_model": result.get("model", specialist_model),
                    "calendar_specialist_reason": "visible_requested_date",
                }
        decision = base_choose(state, goal, history)
        decision["calendar_base_target"] = decision.get("target")
        decision["calendar_base_choice"] = decision.get("choice")
        decision["calendar_preempted_base"] = False
        specialist_request = calendar_specialist_request(decision["request"], specialist_model)
        if specialist_request is None or decision["operation"] != "CLICK":
            decision["calendar_specialist_used"] = False
            return decision

        criteria = specialist_request["questions"]["click_target"]["criteria"]
        started = time.perf_counter()
        if specialist_model == "exact":
            result = {"model": "exact-calendar-controller"}
            answer = exact_date_answer(specialist_request)
        else:
            result = _post_json(
                ModelConfig(
                    name=specialist_model,
                    endpoint=base_config.endpoint,
                    api_key=base_config.api_key,
                ),
                specialist_request,
            )
            answer = _validate_choice(result["answers"].get("click_target", {}), criteria)
        _, targets, _ = action_space(state["actions"])
        target = str(answer["choice"])
        action = targets["CLICK"][target]
        decision.update({
            "choice": action["id"],
            "target": target,
            "probabilities": {
                candidate["id"]: answer["probabilities"][label]
                for label, candidate in targets["CLICK"].items()
                if label in answer["probabilities"]
            },
            "target_probabilities": answer["probabilities"],
            "target_confidence": answer["confidence"],
            "calendar_specialist_used": True,
            "calendar_specialist_request": specialist_request,
            "calendar_specialist_model": result.get("model", specialist_model),
            "latency_ms": decision["latency_ms"] + round((time.perf_counter() - started) * 1000),
        })
        decision["raw_answers"]["click_target"] = answer
        return decision

    return choose
