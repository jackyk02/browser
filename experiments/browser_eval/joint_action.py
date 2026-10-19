"""One-question operation-and-target adapter for the browser harness."""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict

from .canonical_candidates import INDEX_RE, airport_codes
from .protocol import ModelConfig, _post_json, _validate_choice, build_request
from .structure_calendar_specialist_dataset import _candidate_date

SPACE_RE = re.compile(r"\s+")


def _text(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("element", value.get("label", ""))
    return SPACE_RE.sub(" ", INDEX_RE.sub("", str(value))).strip()


def canonical_action(operation: str, candidate: object) -> str:
    """Return stable action text while leaving mutable details in the state."""
    operation = operation.upper()
    if operation in {"DONE", "BLOCKED", "WAIT", "SCROLL_UP", "SCROLL_DOWN"}:
        return operation.casefold().replace("_", " ")

    text = _text(candidate)
    role = str(candidate.get("role", "")) if isinstance(candidate, dict) else ""
    if operation == "CLICK":
        candidate_date = _candidate_date(candidate)
        if candidate_date:
            target = f"date {candidate_date}"
        elif codes := airport_codes(text):
            target = "airport " + " | ".join(codes)
        else:
            folded = text.casefold()
            if folded == "next":
                target = "next month"
            elif folded == "previous":
                target = "previous month"
            elif folded.startswith("done. search for"):
                target = "confirm calendar"
            else:
                target = text
        return f"click {role + ' ' if role else ''}{target}".strip()
    if operation == "TYPE_TEXT":
        return f"type text into {role + ' ' if role else ''}{text}".strip()
    if operation == "SELECT":
        return f"select {text}".strip()
    return f"{operation.casefold().replace('_', ' ')} {text}".strip()


def flatten_questions(questions: dict) -> tuple[dict[str, object], dict[str, tuple[str, str | None]]]:
    """Flatten operation and target questions into complete action alternatives."""
    operation_question = questions.get("operation", {})
    criteria: dict[str, object] = {}
    actions: dict[str, tuple[str, str | None]] = {}
    for operation, description in operation_question.get("criteria", {}).items():
        operation = str(operation)
        target_question = questions.get(operation.casefold() + "_target")
        if target_question:
            candidates = list(target_question.get("criteria", {}).items())
            canonical = [canonical_action(operation, candidate) for _, candidate in candidates]
            counts = Counter(canonical)
            occurrences: dict[str, int] = defaultdict(int)
            for (target, _), action_text in zip(candidates, canonical, strict=True):
                occurrences[action_text] += 1
                if counts[action_text] > 1:
                    action_text = (
                        f"{action_text} | occurrence {occurrences[action_text]} of {counts[action_text]}"
                    )
                label = f"{operation}:{target}"
                criteria[label] = action_text
                actions[label] = (operation, str(target))
        else:
            criteria[operation] = canonical_action(operation, description)
            actions[operation] = (operation, None)
    return criteria, actions


def joint_request(request: dict, model: str) -> tuple[dict, dict[str, tuple[str, str | None]]]:
    criteria, actions = flatten_questions(request["questions"])
    instructions = request["questions"]["operation"].get("instructions", {})
    return {
        "model": model,
        "state": request["state"],
        "questions": {
            "action": {
                "type": "choice",
                "criteria": criteria,
                # Keep the verified operation question verbatim. The complete
                # action candidates make the choice joint, while identical
                # state text lets us reuse its frozen-Qwen embedding exactly.
                "instructions": instructions,
            }
        },
    }, actions


def make_joint_action_chooser(config: ModelConfig, prompts: dict[str, str]):
    """Return a chooser that executes one joint CLM action decision."""

    def choose(state, goal, history):
        base, targets, controls, _ = build_request(state, goal, history, config.name, prompts)
        body, actions = joint_request(base, config.name)
        started = time.perf_counter()
        result = _post_json(config, body)
        answer = _validate_choice(result["answers"].get("action", {}), actions)
        label = answer["choice"]
        operation, target = actions[label]
        if target is not None:
            choice = targets[operation][target]["id"]
        else:
            choice = controls[operation]["id"] if operation in controls else operation
        action_probabilities = answer["probabilities"]
        operation_probabilities = {
            candidate_operation: sum(
                probability
                for candidate_label, probability in action_probabilities.items()
                if actions[candidate_label][0] == candidate_operation
            )
            for candidate_operation in {value[0] for value in actions.values()}
        }
        target_probabilities = {
            candidate_target: probability
            for candidate_label, probability in action_probabilities.items()
            if actions[candidate_label][0] == operation
            and (candidate_target := actions[candidate_label][1]) is not None
        }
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
                for candidate_label, probability in action_probabilities.items()
                for candidate_operation, candidate_target in [actions[candidate_label]]
            },
            "operation_probabilities": operation_probabilities,
            "target_probabilities": target_probabilities,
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
            "request": body,
            "joint_action_label": label,
        }

    return choose
