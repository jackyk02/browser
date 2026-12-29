"""Use one factorized calendar CLM checkpoint for every calendar decision."""

from __future__ import annotations

import time

from .calendar_composite import calendar_specialist_request
from .calendar_stage_composite import calendar_stage_request
from .protocol import ModelConfig, _post_json, _validate_choice, build_request


def calendar_multitask_request(
    request: dict,
    calendar_model: str,
    history: list[dict],
    *,
    abstract_state: bool = False,
) -> tuple[dict, dict[str, str | None]] | None:
    """Build the stage question for the shared multitask calendar checkpoint."""
    routed = calendar_stage_request(
        request,
        calendar_model,
        history,
        abstract_state=abstract_state,
    )
    if routed is None:
        return None
    body, stage_targets = routed
    return body, stage_targets


def make_calendar_multitask_composite_chooser(
    base_config: ModelConfig,
    calendar_model: str,
    prompts: dict[str, str],
    *,
    base_choose,
    tagged_unified_policy: bool = False,
    abstract_calendar_stage_state: bool = False,
):
    """Ask about calendar actions when the picker is open, otherwise use the base chooser."""

    def choose(state, goal, history):
        started = time.perf_counter()
        request, targets, controls, operations = build_request(
            state, goal, history, base_config.name, prompts,
        )
        routed = calendar_multitask_request(
            request,
            calendar_model,
            history,
            abstract_state=abstract_calendar_stage_state,
        )
        if routed is None:
            return base_choose(state, goal, history)
        calendar_request, stage_targets = routed
        if tagged_unified_policy:
            from .unified_policy import tag_policy_request

            calendar_request = tag_policy_request(calendar_request)
        result = _post_json(
            ModelConfig(calendar_model, base_config.endpoint, base_config.api_key),
            calendar_request,
        )
        stage_answer = _validate_choice(
            result["answers"].get("calendar_stage", {}),
            calendar_request["questions"]["calendar_stage"]["criteria"],
        )
        stage = str(stage_answer["choice"])
        date_answer = None
        date_result = None

        if stage == "wait":
            action = controls["WAIT"]
            operation = "WAIT"
            target = None
        elif stage == "select_date":
            exact_request = calendar_specialist_request(request, calendar_model)
            if exact_request is None:
                return base_choose(state, goal, history)
            if tagged_unified_policy:
                from .unified_policy import tag_policy_request

                exact_request = tag_policy_request(exact_request)
            # Reuse the same calendar checkpoint with the exact compact state it
            # was trained on.  This is a second cached request, not another head.
            date_result = _post_json(
                ModelConfig(calendar_model, base_config.endpoint, base_config.api_key),
                exact_request,
            )
            date_question = exact_request["questions"]["click_target"]
            date_answer = _validate_choice(
                date_result["answers"].get("click_target", {}),
                date_question["criteria"],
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
        stage_server_ms = result.get("_transport", {}).get("server_latency_ms") or 0.0
        date_server_ms = (
            date_result.get("_transport", {}).get("server_latency_ms") or 0.0
            if date_result else 0.0
        )
        server_latency_ms = stage_server_ms + date_server_ms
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
            "target_probabilities": (
                date_answer["probabilities"] if date_answer else {}
            ),
            "target_confidence": date_answer["confidence"] if date_answer else None,
            "raw_answers": {
                "calendar_stage": stage_answer,
                **({"click_target": date_answer} if date_answer else {}),
            },
            "model": result.get("model", calendar_model),
            "usage": {
                key: int(result.get("usage", {}).get(key, 0) or 0)
                + int(date_result.get("usage", {}).get(key, 0) or 0)
                if date_result else int(result.get("usage", {}).get(key, 0) or 0)
                for key in ("billing_units", "input_tokens", "output_tokens")
            },
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms)
                if server_latency_ms is not None else None
            ),
            "request": request,
            "calendar_multitask_request": calendar_request,
            "calendar_exact_request": exact_request if date_result else None,
            "calendar_stage": stage,
            "calendar_stage_server_latency_ms": stage_server_ms,
            "calendar_exact_server_latency_ms": date_server_ms if date_result else None,
            "calendar_stage_usage": result.get("usage", {}),
            "calendar_exact_usage": date_result.get("usage", {}) if date_result else None,
            "calendar_multitask_model": result.get("model", calendar_model),
            "calendar_preempted_base": True,
        }

    return choose
