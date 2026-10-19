"""Route ambiguous airport autocomplete targets to a goal-conditioned specialist."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .canonical_candidates import canonical_airport_request
from .protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    action_space,
    build_request,
    make_chooser,
)

IATA_RE = re.compile(r"\(([A-Z]{3})\)")


def airport_specialist_request(request: dict, specialist_model: str) -> dict | None:
    """Condition click candidates on the goal when a requested airport option is visible."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested_codes = set(IATA_RE.findall(goal))
    if not requested_codes:
        return None
    criteria = question.get("criteria", {})
    matching_options = []
    for label, candidate in criteria.items():
        if not isinstance(candidate, dict) or candidate.get("role") != "option":
            continue
        codes = set(IATA_RE.findall(candidate.get("element", "")))
        if requested_codes & codes:
            matching_options.append(str(label))
    if not matching_options:
        return None
    return {
        "model": specialist_model,
        "state": request["state"],
        "questions": {
            "click_target": {
                **question,
                "criteria": {
                    str(label): {"goal": goal, "candidate": candidate}
                    for label, candidate in criteria.items()
                },
            }
        },
    }


def make_airport_composite_chooser(
    base_config: ModelConfig,
    specialist_model: str,
    prompts: dict[str, str],
    base_chooser: Callable | None = None,
    *,
    canonical: bool = False,
    preemptive: bool = False,
):
    """Use the specialist only for visible airport-code autocomplete choices."""
    base_choose = base_chooser or make_chooser(base_config, prompts)

    def choose(state, goal, history):
        request, _, _, _ = build_request(
            state,
            goal,
            history,
            base_config.name,
            prompts,
        )
        specialist_request = (
            canonical_airport_request(request, specialist_model)
            if canonical
            else airport_specialist_request(request, specialist_model)
        )
        if specialist_request is None:
            decision = base_choose(state, goal, history)
            decision["airport_base_target"] = decision.get("target")
            decision["airport_base_choice"] = decision.get("choice")
            decision["airport_specialist_used"] = False
            decision["airport_preempted_base"] = False
            return decision

        started = time.perf_counter()
        specialist_config = ModelConfig(
            name=specialist_model,
            endpoint=base_config.endpoint,
            api_key=base_config.api_key,
        )
        if preemptive:
            specialist_result = _post_json(specialist_config, specialist_request)
            criteria = specialist_request["questions"]["click_target"]["criteria"]
            answer = _validate_choice(
                specialist_result["answers"].get("click_target", {}),
                criteria,
            )
            _, targets, _ = action_space(state["actions"])
            target = str(answer["choice"])
            action = targets["CLICK"][target]
            latency_ms = round((time.perf_counter() - started) * 1000)
            server_latency_ms = specialist_result.get("_transport", {}).get("server_latency_ms")
            target_probabilities = answer["probabilities"]
            operation_probabilities = {"CLICK": 1.0}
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
                "model": specialist_result.get("model", specialist_model),
                "usage": specialist_result.get("usage", {}),
                "latency_ms": latency_ms,
                "server_latency_ms": server_latency_ms,
                "transport_overhead_ms": (
                    max(0, latency_ms - server_latency_ms)
                    if server_latency_ms is not None else None
                ),
                "request": request,
                "airport_base_target": None,
                "airport_base_choice": None,
                "airport_specialist_used": True,
                "airport_specialist_request": specialist_request,
                "airport_specialist_model": specialist_result.get("model", specialist_model),
                "airport_preempted_base": True,
            }
        with ThreadPoolExecutor(max_workers=2) as pool:
            base_future = pool.submit(base_choose, state, goal, history)
            specialist_future = pool.submit(_post_json, specialist_config, specialist_request)
            decision = base_future.result()
            specialist_result = specialist_future.result() if decision["operation"] == "CLICK" else None
        decision["airport_base_target"] = decision.get("target")
        decision["airport_base_choice"] = decision.get("choice")
        decision["airport_preempted_base"] = False
        if decision["operation"] != "CLICK":
            decision["airport_specialist_used"] = False
            decision["latency_ms"] = round((time.perf_counter() - started) * 1000)
            return decision

        criteria = specialist_request["questions"]["click_target"]["criteria"]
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
            "airport_specialist_used": True,
            "airport_specialist_request": specialist_request,
            "airport_specialist_model": specialist_result.get("model", specialist_model),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        })
        decision["raw_answers"]["click_target"] = answer
        return decision

    return choose
