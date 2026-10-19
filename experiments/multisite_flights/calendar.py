"""Route dense cross-site calendars to the existing learned calendar head."""

from __future__ import annotations

import copy
import re
import time
from datetime import datetime

from experiments.browser_eval.calendar_composite import (
    GOAL_DATE_RE,
    _iso_date,
    calendar_specialist_request,
)
from experiments.browser_eval.calendar_multitask_composite import (
    calendar_multitask_request,
)
from experiments.browser_eval.calendar_stage_composite import STAGE_TEXT
from experiments.browser_eval.protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    build_request,
)

SHORT_DATE = re.compile(
    r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s*"
    r"(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(?P<day>\d{1,2})\b",
    re.IGNORECASE,
)

BOOKING_UNSELECTED_DATE = re.compile(
    r",?\s*Select as departure date\b", re.IGNORECASE,
)
ISO_HISTORY_DATE = re.compile(r"\bdate\s+(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


def _dense_choice_ids(request: dict, question_name: str) -> tuple[dict, dict[str, str]]:
    """Use compact model-only IDs while preserving every observed browser target.

    Booking date elements are commonly numbered ``3, 5, ... 123``. Passing
    those sparse numeric strings through the serving stack can make a large
    exact-date request stall even though the candidate descriptions are tiny.
    Choice labels have no semantic meaning to CLM, so expose dense temporary
    labels and map the selected label back to the original browser element.
    """
    normalized = copy.deepcopy(request)
    question = normalized["questions"][question_name]
    original = question.get("criteria", {})
    dense_to_original = {
        str(index): str(original_id)
        for index, original_id in enumerate(original)
    }
    question["criteria"] = {
        dense_id: original[original_id]
        for dense_id, original_id in dense_to_original.items()
    }
    return normalized, dense_to_original


def _normalize_provider_calendar(request: dict, history: list[dict]) -> dict:
    """Translate provider labels into the calendar head's stable vocabulary.

    Booking calls its navigation controls ``Previous month``/``Next month``
    and appends ``Select as departure date`` to every unselected day.  The
    Google-trained calendar representation expects ``Previous``/``Next`` and
    reserves ``departure date`` for the day that is already selected.  Without
    this normalization the router exposes only WAIT and falsely marks the last
    visible Booking day as selected.
    """
    page = request.get("state", {}).get("page", {})
    page_text = str(page.get("text", "")).casefold()
    page_url = str(page.get("url", "")).casefold()
    is_booking = "site: booking" in page_text or "booking.com/" in page_url
    is_expedia = "site: expedia" in page_text or "expedia.com/" in page_url
    if not is_booking and not is_expedia:
        return request
    normalized = copy.deepcopy(request)
    question = normalized.get("questions", {}).get("click_target", {})
    selected_iso = None
    if history:
        match = re.search(
            r"\bdate\s+(\d{4}-\d{2}-\d{2})\b",
            str(history[-1].get("action", "")),
            re.IGNORECASE,
        )
        if match is not None:
            selected_iso = match.group(1)
    criteria = question.get("criteria", {})
    for label, description in list(criteria.items()):
        if not isinstance(description, dict):
            continue
        if is_booking and str(description.get("role", "")).casefold() == "checkbox":
            # Booking exposes the same day as both a gridcell and a nested
            # checkbox.  Keep one semantic action so exact-date selection has
            # a unique target, matching the expert's executable gridcell.
            criteria.pop(label)
            continue
        element = str(description.get("element", ""))
        element = re.sub(
            r"^(\[\d+\]\s*)Previous month\s*$", r"\1Previous", element,
            flags=re.IGNORECASE,
        )
        element = re.sub(
            r"^(\[\d+\]\s*)Next month\s*$", r"\1Next", element,
            flags=re.IGNORECASE,
        )
        if is_booking and str(description.get("selected", "false")).casefold() != "true":
            element = BOOKING_UNSELECTED_DATE.sub("", element)
        if is_expedia:
            element = re.sub(
                r",?\s*Selected date\b", ", departure date.", element,
                flags=re.IGNORECASE,
            )
        if is_booking or is_expedia:
            match = re.search(r"\bdate\s+(\d{4}-\d{2}-\d{2})\b", element, re.IGNORECASE)
            if match is not None:
                candidate = datetime.fromisoformat(match.group(1))
                selected_flag = (
                    str(description.get("selected", "false")).casefold() == "true"
                    or str(description.get("checked", "false")).casefold() == "true"
                    or match.group(1) == selected_iso
                )
                suffix = ", departure date." if selected_flag else ""
                prefix = re.match(r"^(\[\d+\]\s*)", element)
                element = (
                    (prefix.group(1) if prefix else "")
                    + f"{candidate:%A, %B} {candidate.day}, {candidate.year}"
                    + suffix
                )
        description["element"] = element.strip()
    return normalized


def _normalize_provider_history(history: list[dict]) -> list[dict]:
    """Map provider-specific action labels to the shared calendar vocabulary."""
    normalized = copy.deepcopy(history)
    for item in normalized:
        action = str(item.get("action", "")).strip()
        if action.casefold() == "next month":
            item["action"] = "Next"
        elif action.casefold() == "previous month":
            item["action"] = "Previous"
        elif match := ISO_HISTORY_DATE.search(action):
            value = datetime.fromisoformat(match.group(1))
            item["action"] = f"{value:%A, %B} {value.day}, {value.year}"
    return normalized


def _expanded_selected_date_target(request: dict) -> tuple[str, str] | None:
    """Map an expanded date field showing the goal date to calendar confirm."""
    question = request.get("questions", {}).get("click_target", {})
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested_match = GOAL_DATE_RE.search(goal)
    if requested_match is None:
        return None
    requested = _iso_date(requested_match)
    requested_day = datetime.fromisoformat(requested)
    matches = []
    for target, description in question.get("criteria", {}).items():
        if not isinstance(description, dict) or description.get("expanded") != "true":
            continue
        element = str(description.get("element", ""))
        parsed = SHORT_DATE.search(element)
        if parsed is None:
            continue
        shown = datetime.strptime(
            f"{parsed.group('month')} {parsed.group('day')} {requested_day.year}",
            "%b %d %Y",
        ).date()
        if shown == requested_day.date():
            matches.append(str(target))
    if len(matches) != 1:
        return None
    return matches[0], requested


def multisite_calendar_request(request: dict, model: str, history: list[dict]):
    request = _normalize_provider_calendar(request, history)
    normalized_history = _normalize_provider_history(history)
    routed = calendar_multitask_request(
        request, model, normalized_history,
    )
    if routed is None:
        # Booking/Expedia briefly expose only navigation controls while their
        # calendar grid is being replaced.  Keep that transient state inside
        # the learned calendar path and offer only the safe settle action;
        # otherwise the general head can click the same arrow a second time.
        last = str(normalized_history[-1].get("action", "")).casefold() if normalized_history else ""
        criteria = request.get("questions", {}).get("click_target", {}).get("criteria", {})
        descriptions = [
            value for value in criteria.values() if isinstance(value, dict)
        ]
        has_navigation = any(
            re.sub(r"^\[\d+\]\s*", "", str(value.get("element", ""))).strip().casefold()
            in {"next", "previous"}
            for value in descriptions
        )
        date_like = sum(
            str(value.get("role", "")).casefold() in {"gridcell", "checkbox"}
            or ISO_HISTORY_DATE.search(str(value.get("element", ""))) is not None
            for value in descriptions
        )
        if has_navigation or date_like >= 3:
            requested = GOAL_DATE_RE.search(
                str(request.get("questions", {}).get("click_target", {}).get("instructions", {}).get("goal", ""))
            )
            if requested is not None:
                return ({
                    "model": model,
                    "state": {
                        "requested_date": _iso_date(requested),
                        "calendar_transition": "in_progress",
                        "last_calendar_action": (
                            "next_month" if last == "next"
                            else "previous_month" if last == "previous"
                            else "none"
                        ),
                    },
                    "questions": {
                        "calendar_stage": {
                            "type": "choice",
                            "criteria": {"wait": "wait for the calendar animation to settle"},
                            "instructions": (
                                "Choose the next calendar stage needed to reach requested_date. "
                                "After a navigation click, wait once for the calendar to settle."
                            ),
                        }
                    },
                }, {"wait": None})
        return None
    body, stage_targets = routed
    selected = _expanded_selected_date_target(request)
    if selected is not None:
        target, requested = selected
        # Expedia exposes an explicit Done button. Booking currently does not,
        # so closing its expanded date field is the executable confirmation.
        stage_targets.setdefault("confirm", target)
        stage_targets.pop("select_date", None)
        criteria = body["questions"]["calendar_stage"]["criteria"]
        criteria.pop("select_date", None)
        criteria["confirm"] = STAGE_TEXT["confirm"]
        body["state"]["selected_date"] = requested
    return body, stage_targets


def make_multisite_calendar_chooser(
    base_config: ModelConfig,
    calendar_model: str,
    prompts: dict,
    *,
    base_choose,
):
    """Use one learned calendar checkpoint and one general browser checkpoint."""

    def choose(state, goal, history):
        started = time.perf_counter()
        request, targets, controls, operations = build_request(
            state, goal, history, base_config.name, prompts,
        )
        normalized_request = _normalize_provider_calendar(request, history)
        routed = multisite_calendar_request(
            normalized_request, calendar_model, history,
        )
        if routed is None:
            return base_choose(state, goal, history)
        calendar_request, stage_targets = routed
        endpoint = ModelConfig(calendar_model, base_config.endpoint, base_config.api_key)
        stage_result = _post_json(endpoint, calendar_request)
        stage_answer = _validate_choice(
            stage_result["answers"].get("calendar_stage", {}),
            calendar_request["questions"]["calendar_stage"]["criteria"],
        )
        stage = str(stage_answer["choice"])
        date_answer = None
        date_result = None
        exact_request = None

        if stage == "wait":
            action = controls["WAIT"]
            operation = "WAIT"
            target = None
        elif stage == "select_date":
            exact_request = calendar_specialist_request(
                normalized_request, calendar_model,
            )
            if exact_request is None:
                return base_choose(state, goal, history)
            exact_request, dense_to_target = _dense_choice_ids(
                exact_request, "click_target",
            )
            date_result = _post_json(endpoint, exact_request)
            date_answer = _validate_choice(
                date_result["answers"].get("click_target", {}),
                exact_request["questions"]["click_target"]["criteria"],
            )
            dense_choice = str(date_answer["choice"])
            target = dense_to_target[dense_choice]
            date_answer = {
                **date_answer,
                "choice": target,
                "probabilities": {
                    dense_to_target[str(candidate)]: probability
                    for candidate, probability in date_answer["probabilities"].items()
                },
            }
            action = targets["CLICK"][target]
            operation = "CLICK"
        else:
            target = stage_targets.get(stage)
            if target is None or target not in targets.get("CLICK", {}):
                return base_choose(state, goal, history)
            action = targets["CLICK"][target]
            operation = "CLICK"

        latency_ms = round((time.perf_counter() - started) * 1000)
        stage_server_ms = stage_result.get("_transport", {}).get("server_latency_ms") or 0.0
        date_server_ms = (
            date_result.get("_transport", {}).get("server_latency_ms") or 0.0
            if date_result else 0.0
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
            "operation_probabilities": {
                candidate: float(candidate == operation) for candidate in operations
            },
            "target_probabilities": date_answer["probabilities"] if date_answer else {},
            "target_confidence": date_answer["confidence"] if date_answer else None,
            "raw_answers": {
                "calendar_stage": stage_answer,
                **({"click_target": date_answer} if date_answer else {}),
            },
            "model": stage_result.get("model", calendar_model),
            "usage": {
                key: int(stage_result.get("usage", {}).get(key, 0) or 0)
                + (
                    int(date_result.get("usage", {}).get(key, 0) or 0)
                    if date_result else 0
                )
                for key in ("billing_units", "input_tokens", "output_tokens")
            },
            "latency_ms": latency_ms,
            "server_latency_ms": stage_server_ms + date_server_ms,
            "transport_overhead_ms": max(
                0, latency_ms - stage_server_ms - date_server_ms,
            ),
            "request": request,
            "calendar_multitask_request": calendar_request,
            "calendar_exact_request": exact_request,
            "calendar_stage": stage,
            "calendar_multitask_model": stage_result.get("model", calendar_model),
            "calendar_preempted_base": True,
        }

    return choose
