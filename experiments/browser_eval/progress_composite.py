"""Route Departure-versus-Search click targets to a small progress specialist."""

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


def _label(candidate: dict) -> str:
    return str(candidate.get("element", "")).split("] ", 1)[-1].strip()


def _field_label(labels: list[str], prefix: str) -> str:
    return next(
        (
            label.removeprefix("Open ")
            for label in labels
            if label.startswith(prefix) or label.startswith(f"Open {prefix}")
        ),
        "",
    )


def progress_specialist_request(request: dict, specialist_model: str) -> dict | None:
    """Return a click-target request when both route fields are populated."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    criteria = question.get("criteria", {})
    labels = [_label(candidate) for candidate in criteria.values()]
    origin = _field_label(labels, "Where from?")
    destination = _field_label(labels, "Where to?")
    if origin in {"", "Where from?"}:
        return None
    if destination in {"", "Where to?"}:
        return None
    if not any(label.startswith("Search") for label in labels):
        return None
    return {
        "model": specialist_model,
        "state": request["state"],
        "questions": {"click_target": question},
    }


def make_progress_composite_chooser(
    base_config: ModelConfig,
    specialist_model: str,
    prompts: dict[str, str],
    base_chooser: Callable | None = None,
):
    """Use the progress specialist only to recover suspicious base CLICK targets.

    A normal base choice of Departure or Search is already consistent with the
    route-complete state, so invoking a second model cannot improve that
    decision.  The specialist is reserved for cases where the base model tries
    to revisit another control after both route fields have been populated.
    """
    base_choose = base_chooser or make_chooser(base_config, prompts)

    def choose(state, goal, history):
        started = time.perf_counter()
        decision = base_choose(state, goal, history)
        decision["progress_base_target"] = decision.get("target")
        request = decision.get("request")
        if not isinstance(request, dict):
            request, _, _, _ = build_request(
                state,
                goal,
                history,
                base_config.name,
                prompts,
            )
        specialist_request = progress_specialist_request(request, specialist_model)

        if specialist_request is None:
            decision["progress_specialist_used"] = False
            decision["progress_specialist_reason"] = "route_not_complete"
            return decision

        if decision.get("operation") != "CLICK":
            decision["progress_specialist_used"] = False
            decision["progress_specialist_reason"] = "base_operation_not_click"
            return decision

        criteria = specialist_request["questions"]["click_target"]["criteria"]
        base_candidate = criteria.get(str(decision.get("target")), {})
        base_label = _label(base_candidate)
        if base_label.startswith(("Open Departure", "Search")):
            decision["progress_specialist_used"] = False
            decision["progress_specialist_reason"] = "base_target_already_valid"
            return decision

        specialist_config = ModelConfig(
            name=specialist_model,
            endpoint=base_config.endpoint,
            api_key=base_config.api_key,
        )
        specialist_result = _post_json(specialist_config, specialist_request)
        answer = _validate_choice(
            specialist_result["answers"].get("click_target", {}),
            criteria,
        )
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
            "progress_specialist_used": True,
            "progress_specialist_reason": "suspicious_route_complete_target",
            "progress_specialist_request": specialist_request,
            "progress_specialist_model": specialist_result.get("model", specialist_model),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        })
        decision["raw_answers"]["click_target"] = answer
        return decision

    return choose
