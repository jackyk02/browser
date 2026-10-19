"""Route uncertain primary choices to a stronger fallback chooser."""

from __future__ import annotations

import time


def probability_margin(decision: dict) -> float:
    probabilities = decision["raw_answers"]["action"]["probabilities"]
    ordered = sorted((float(value) for value in probabilities.values()), reverse=True)
    return ordered[0] - (ordered[1] if len(ordered) > 1 else 0.0)


def make_selective_fallback_chooser(
    primary,
    fallback,
    threshold: float,
    *,
    fallback_on_repeat: bool = False,
):
    """Use fallback when the primary top1-minus-top2 margin is below threshold."""
    if not 0 <= threshold <= 1:
        raise ValueError("fallback margin threshold must be between zero and one")

    def choose(state, goal, history):
        started = time.perf_counter()
        primary_decision = primary(state, goal, history)
        margin = probability_margin(primary_decision)
        selected_label = next(
            (
                action.get("label")
                for action in state.get("actions", [])
                if action.get("id") == primary_decision.get("choice")
            ),
            None,
        )
        repeated = bool(
            fallback_on_repeat
            and history
            and (
                (
                    selected_label is not None
                    and any(item.get("action") == selected_label for item in history)
                )
                or any(
                    item.get("choice") == primary_decision.get("choice") for item in history
                )
            )
        )
        if margin >= threshold and not repeated:
            return {
                **primary_decision,
                "routing": {
                    "used_fallback": False,
                    "primary_margin": margin,
                    "threshold": threshold,
                    "primary_model": primary_decision.get("model"),
                    "reason": "primary_confident",
                },
            }
        fallback_decision = fallback(state, goal, history)
        combined_latency_ms = round((time.perf_counter() - started) * 1000)
        return {
            **fallback_decision,
            "latency_ms": combined_latency_ms,
            "routing": {
                "used_fallback": True,
                "primary_margin": margin,
                "threshold": threshold,
                "primary_model": primary_decision.get("model"),
                "fallback_model": fallback_decision.get("model"),
                "primary_latency_ms": primary_decision.get("latency_ms"),
                "primary_server_latency_ms": primary_decision.get("server_latency_ms"),
                "fallback_latency_ms": fallback_decision.get("latency_ms"),
                "reason": "repeated_action" if repeated else "low_margin",
            },
        }

    return choose
