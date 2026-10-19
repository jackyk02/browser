"""Use a compact learned CLM head for the stable Google Flights route form."""

from __future__ import annotations

import re
import time
import unicodedata

from .build_form_stage_dataset import GOAL_RE, STAGE_TEXT
from .protocol import ModelConfig, _post_json, _validate_choice, build_request


def _plain(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _candidate_label(candidate: dict) -> str:
    return re.sub(r"^\[\d+\]\s*", "", str(candidate.get("element", ""))).strip()


def form_stage_request(
    request: dict,
    stage_model: str,
    history: list[dict],
) -> tuple[dict, dict[str, tuple[str, str] | None]] | None:
    """Map a live one-way form to a compact learned stage choice."""
    page = request.get("state", {}).get("page", {})
    if "/travel/flights/search" in str(page.get("url", "")):
        return None
    elements = request.get("state", {}).get("elements", [])
    values = {str(item.get("label", "")).strip(): str(item.get("value", "")).strip()
              for item in elements}
    if not any(value.casefold() == "one way" for value in values.values()):
        return None
    if not {"Where from?", "Where to?", "Departure"}.issubset(values):
        return None

    operation_question = request.get("questions", {}).get("operation", {})
    instructions = operation_question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    match = GOAL_RE.search(goal)
    if not match:
        return None

    targets: dict[str, tuple[str, str] | None] = {"wait": None}
    for label, candidate in request.get("questions", {}).get("type_text_target", {}).get("criteria", {}).items():
        text = _candidate_label(candidate)
        if text.startswith("Where from?"):
            targets["fill_origin"] = ("TYPE_TEXT", str(label))
        elif text.startswith("Where to?"):
            targets["fill_destination"] = ("TYPE_TEXT", str(label))
    for label, candidate in request.get("questions", {}).get("click_target", {}).get("criteria", {}).items():
        text = _candidate_label(candidate)
        if text == "Open Departure":
            targets["open_departure"] = ("CLICK", str(label))
        elif text == "Search":
            targets["search"] = ("CLICK", str(label))
    if not {"fill_origin", "fill_destination", "open_departure"}.issubset(targets):
        return None

    origin = values["Where from?"]
    destination = values["Where to?"]
    last = "none"
    if history:
        action = str(history[-1].get("action", "")).strip().casefold()
        if action == "search":
            last = "search"
        elif action in {"wait", "wait for the page to update"}:
            last = "wait"
    body = {
        "model": stage_model,
        "state": {
            "origin_matches_requested": bool(origin) and _plain(match.group("origin")) in _plain(origin),
            "destination_matches_requested": (
                bool(destination) and _plain(match.group("destination")) in _plain(destination)
            ),
            "departure_complete": bool(values["Departure"]),
            "last_form_action": last,
        },
        "questions": {
            "form_stage": {
                "type": "choice",
                "criteria": {stage: STAGE_TEXT[stage] for stage in STAGE_TEXT if stage in targets},
                "instructions": "Choose the next incomplete route-form stage.",
            },
        },
    }
    return body, targets


def make_form_stage_composite_chooser(
    base_config: ModelConfig,
    stage_model: str,
    prompts: dict[str, str],
    *,
    base_choose,
):
    """Preempt eligible one-way form states with a learned semantic stage head."""
    def choose(state, goal, history):
        started = time.perf_counter()
        request, targets, controls, operations = build_request(
            state, goal, history, base_config.name, prompts,
        )
        routed = form_stage_request(request, stage_model, history)
        if routed is None:
            return base_choose(state, goal, history)
        stage_request, stage_targets = routed
        result = _post_json(ModelConfig(stage_model, base_config.endpoint, base_config.api_key), stage_request)
        answer = _validate_choice(
            result["answers"].get("form_stage", {}),
            stage_request["questions"]["form_stage"]["criteria"],
        )
        stage = str(answer["choice"])
        routed_target = stage_targets[stage]
        if routed_target is None:
            operation = "WAIT"
            target = None
            action = controls["WAIT"]
        else:
            operation, target = routed_target
            action = targets[operation][target]
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_ms = result.get("_transport", {}).get("server_latency_ms") or 0.0
        return {
            "choice": action["id"],
            "operation": operation,
            "target": target,
            "confidence": answer["confidence"],
            "probabilities": {action["id"]: 1.0},
            "operation_probabilities": {candidate: float(candidate == operation) for candidate in operations},
            "target_probabilities": {target: 1.0} if target is not None else {},
            "target_confidence": answer["confidence"],
            "raw_answers": {"form_stage": answer},
            "model": result.get("model", stage_model),
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_ms,
            "transport_overhead_ms": max(0, latency_ms - server_ms),
            "request": request,
            "form_stage_request": stage_request,
            "form_stage": stage,
            "form_stage_model": result.get("model", stage_model),
            "form_stage_preempted_base": True,
        }

    return choose
