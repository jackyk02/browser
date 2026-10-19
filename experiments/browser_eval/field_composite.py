"""Route origin/destination text-target choices to a goal-conditioned specialist."""

from __future__ import annotations

import time
from collections.abc import Callable

from .protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    action_space,
    build_request,
    make_chooser,
)


def _field_label(candidate: dict) -> str:
    return str(candidate.get("element", "")).split("] ", 1)[-1].strip()


def _expected_route_field_target(criteria: dict) -> str | None:
    """Return the next incomplete route field, using visible selected labels."""
    fields = {}
    for target, candidate in criteria.items():
        label = _field_label(candidate).removeprefix("Open ")
        for prefix in ("Where from?", "Where to?"):
            if label.startswith(prefix):
                fields[prefix] = (str(target), label.removeprefix(prefix).strip())
                break
    if set(fields) != {"Where from?", "Where to?"}:
        return None
    if not fields["Where from?"][1]:
        return fields["Where from?"][0]
    if not fields["Where to?"][1]:
        return fields["Where to?"][0]
    return None


def field_specialist_request(
    request: dict,
    specialist_model: str,
    goal_conditioned: bool = True,
) -> dict | None:
    """Condition editable flight-field candidates on the complete goal."""
    question = request.get("questions", {}).get("type_text_target")
    if not question:
        return None
    criteria = question.get("criteria", {})
    labels = [_field_label(candidate) for candidate in criteria.values()]
    if not any(label.startswith("Where from?") for label in labels):
        return None
    if not any(label.startswith("Where to?") for label in labels):
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    if not goal:
        return None
    selected_question = {
        **question,
        "criteria": {
            str(label): {"goal": goal, "candidate": candidate}
            for label, candidate in criteria.items()
        },
    } if goal_conditioned else question
    return {
        "model": specialist_model,
        "state": request["state"],
        "questions": {
            "type_text_target": selected_question,
        },
    }


def make_field_composite_chooser(
    base_config: ModelConfig,
    specialist_model: str,
    prompts: dict[str, str],
    base_chooser: Callable | None = None,
    goal_conditioned: bool = True,
):
    """Use the specialist only to recover a suspicious route-field target."""
    base_choose = base_chooser or make_chooser(base_config, prompts)

    def choose(state, goal, history):
        started = time.perf_counter()
        decision = base_choose(state, goal, history)
        decision["field_base_target"] = decision.get("target")
        decision["field_base_choice"] = decision.get("choice")
        request = decision.get("request")
        if not isinstance(request, dict):
            request, _, _, _ = build_request(
                state,
                goal,
                history,
                base_config.name,
                prompts,
            )
        specialist_request = field_specialist_request(
            request, specialist_model, goal_conditioned,
        )
        if specialist_request is None:
            decision["field_specialist_used"] = False
            decision["field_specialist_reason"] = "not_route_field_state"
            return decision

        if decision.get("operation") != "TYPE_TEXT":
            decision["field_specialist_used"] = False
            decision["field_specialist_reason"] = "base_operation_not_type_text"
            return decision

        criteria = specialist_request["questions"]["type_text_target"]["criteria"]
        expected_target = _expected_route_field_target(
            request["questions"]["type_text_target"]["criteria"],
        )
        if expected_target is None:
            decision["field_specialist_used"] = False
            decision["field_specialist_reason"] = "route_fields_already_complete"
            return decision
        if str(decision.get("target")) == expected_target:
            decision["field_specialist_used"] = False
            decision["field_specialist_reason"] = "base_target_already_valid"
            return decision

        specialist_config = ModelConfig(
            name=specialist_model,
            endpoint=base_config.endpoint,
            api_key=base_config.api_key,
        )
        specialist_result = _post_json(specialist_config, specialist_request)
        answer = _validate_choice(
            specialist_result["answers"].get("type_text_target", {}),
            criteria,
        )
        _, targets, _ = action_space(state["actions"])
        target = str(answer["choice"])
        action = targets["TYPE_TEXT"][target]
        decision.update({
            "choice": action["id"],
            "target": target,
            "probabilities": {
                candidate["id"]: answer["probabilities"][label]
                for label, candidate in targets["TYPE_TEXT"].items()
                if label in answer["probabilities"]
            },
            "target_probabilities": answer["probabilities"],
            "target_confidence": answer["confidence"],
            "field_specialist_used": True,
            "field_specialist_reason": "suspicious_route_field_target",
            "field_specialist_request": specialist_request,
            "field_specialist_model": specialist_result.get("model", specialist_model),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        })
        decision["raw_answers"]["type_text_target"] = answer
        return decision

    return choose
