"""Route suspicious Google Flights result-page operations to a terminal specialist."""

from __future__ import annotations

import time
from collections.abc import Callable

from .protocol import ModelConfig, _post_json, _validate_choice, action_space, build_request, make_chooser

TERMINAL_OPERATIONS = {"WAIT", "DONE"}


def terminal_specialist_request(request: dict, specialist_model: str) -> dict | None:
    """Return an operation-only request for a Google Flights results page."""
    page = request.get("state", {}).get("page", {})
    question = request.get("questions", {}).get("operation")
    if "/flights/search" not in page.get("url", "") or not question:
        return None
    if not TERMINAL_OPERATIONS <= set(question.get("criteria", {})):
        return None
    return {
        "model": specialist_model,
        "state": request["state"],
        "questions": {"operation": question},
    }


def make_terminal_composite_chooser(
    base_config: ModelConfig,
    specialist_model: str,
    prompts: dict[str, str],
    base_chooser: Callable | None = None,
    preemptive: bool = False,
):
    """Use the specialist only when the base leaves a Flights results page."""
    base_choose = base_chooser or make_chooser(base_config, prompts)

    def choose(state, goal, history):
        started = time.perf_counter()
        if preemptive:
            request, _, controls, operations = build_request(
                state,
                goal,
                history,
                base_config.name,
                prompts,
            )
            specialist_request = terminal_specialist_request(request, specialist_model)
            if specialist_request is not None:
                specialist_config = ModelConfig(
                    name=specialist_model,
                    endpoint=base_config.endpoint,
                    api_key=base_config.api_key,
                )
                specialist_result = _post_json(specialist_config, specialist_request)
                criteria = specialist_request["questions"]["operation"]["criteria"]
                answer = _validate_choice(
                    specialist_result["answers"].get("operation", {}),
                    criteria,
                )
                operation = str(answer["choice"])
                if operation in TERMINAL_OPERATIONS:
                    choice = controls[operation]["id"] if operation in controls else operation
                    latency_ms = round((time.perf_counter() - started) * 1000)
                    server_ms = (
                        specialist_result.get("_transport", {}).get("server_latency_ms")
                    )
                    return {
                        "choice": choice,
                        "operation": operation,
                        "target": None,
                        "confidence": answer["confidence"],
                        "probabilities": {choice: answer["probabilities"][operation]},
                        "operation_probabilities": {
                            candidate: answer["probabilities"].get(candidate, 0.0)
                            for candidate in operations
                        },
                        "target_probabilities": {},
                        "target_confidence": None,
                        "raw_answers": {"operation": answer},
                        "model": specialist_result.get("model", specialist_model),
                        "usage": specialist_result.get("usage", {}),
                        "latency_ms": latency_ms,
                        "server_latency_ms": server_ms,
                        "transport_overhead_ms": (
                            max(0, latency_ms - server_ms)
                            if server_ms is not None else None
                        ),
                        "request": request,
                        "terminal_specialist_used": True,
                        "terminal_specialist_reason": "preemptive_results_page",
                        "terminal_specialist_request": specialist_request,
                        "terminal_specialist_model": specialist_result.get(
                            "model", specialist_model,
                        ),
                    }
        decision = base_choose(state, goal, history)
        decision["terminal_base_operation"] = decision.get("operation")
        request = decision.get("request")
        if not isinstance(request, dict):
            request, _, _, _ = build_request(
                state,
                goal,
                history,
                base_config.name,
                prompts,
            )
        specialist_request = terminal_specialist_request(request, specialist_model)
        if specialist_request is None:
            decision["terminal_specialist_used"] = False
            decision["terminal_specialist_reason"] = "not_results_page"
            return decision
        if decision.get("operation") in TERMINAL_OPERATIONS:
            decision["terminal_specialist_used"] = False
            decision["terminal_specialist_reason"] = "base_operation_already_terminal"
            return decision

        specialist_config = ModelConfig(
            name=specialist_model,
            endpoint=base_config.endpoint,
            api_key=base_config.api_key,
        )
        specialist_result = _post_json(specialist_config, specialist_request)
        criteria = specialist_request["questions"]["operation"]["criteria"]
        answer = _validate_choice(
            specialist_result["answers"].get("operation", {}),
            criteria,
        )
        operation = str(answer["choice"])
        if operation not in TERMINAL_OPERATIONS:
            decision["terminal_specialist_used"] = True
            decision["terminal_specialist_reason"] = "specialist_kept_nonterminal_operation"
            decision["terminal_specialist_request"] = specialist_request
            decision["terminal_specialist_model"] = specialist_result.get(
                "model", specialist_model,
            )
            decision["latency_ms"] = round((time.perf_counter() - started) * 1000)
            return decision

        _, _, controls = action_space(state["actions"])
        choice = controls[operation]["id"] if operation in controls else operation
        decision.update({
            "choice": choice,
            "operation": operation,
            "target": None,
            "confidence": answer["confidence"],
            "probabilities": {choice: answer["probabilities"][operation]},
            "operation_probabilities": answer["probabilities"],
            "target_probabilities": {},
            "target_confidence": None,
            "terminal_specialist_used": True,
            "terminal_specialist_reason": "suspicious_results_page_operation",
            "terminal_specialist_request": specialist_request,
            "terminal_specialist_model": specialist_result.get("model", specialist_model),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        })
        decision["raw_answers"]["operation"] = answer
        return decision

    return choose
