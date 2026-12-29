"""Conditional CLM policy for Google Flights constraints."""

from __future__ import annotations

import time

from experiments.browser_eval.joint_action import joint_request
from experiments.browser_eval.protocol import _post_json, _validate_choice, build_request
from experiments.browser_eval.stable_flight_state import normalize_joint_body

from .state import make_constraint_request


def make_constraint_chooser(config, prompts, task: dict, base_choose):
    def choose(state, goal, history):
        base, targets, controls, _ = build_request(state, goal, history, config.name, prompts)
        body, actions = joint_request(base, config.name)
        raw_page_text = str(body.get("state", {}).get("page", {}).get("text", ""))
        body = normalize_joint_body(body)
        body.setdefault("state", {}).setdefault("page", {})["results_error"] = (
            "oops, something went wrong" in raw_page_text.casefold()
        )
        # Normalization drops SELECT:n:k elements. All price options share
        # the same slider, so preserve its live value only when they agree.
        current = {
            str(a["current_value"])
            for a in state.get("actions", [])
            if a.get("constraint_price_value") is not None and a.get("current_value") is not None
        }
        if len(current) == 1:
            body["state"]["elements"].insert(
                0, {"role": "slider", "label": "Maximum price", "value": current.pop()}
            )
        routed = make_constraint_request(body, task)
        if routed is None:
            return base_choose(state, goal, history)
        body, retained = routed
        question_id = next(iter(body["questions"]))
        actions = {label: action for label, action in actions.items() if label in retained}
        started = time.perf_counter()
        result = _post_json(config, body)
        answer = _validate_choice(result["answers"].get(question_id, {}), actions)
        label = answer["choice"]
        operation, target = actions[label]
        if target is not None:
            choice = targets[operation][target]["id"]
        else:
            choice = controls[operation]["id"] if operation in controls else operation
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
        probabilities = answer["probabilities"]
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
                for candidate_label, probability in probabilities.items()
                for candidate_operation, candidate_target in [actions[candidate_label]]
            },
            "operation_probabilities": {},
            "target_probabilities": {},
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
            "model_request": body,
            "joint_action_label": label,
            "flight_constraint_mode": True,
        }

    return choose
