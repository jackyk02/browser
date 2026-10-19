"""Measure pooled transport and preemptive calendar routing on identical routes."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from .calendar_composite import make_calendar_composite_chooser
from .collect_recovery import make_task_field_text
from .paired_airport_eval import _load_routes, _variant_summary
from .protocol import DEFAULT_PROMPTS
from .runner import load_env, model_config, run_task


def _decision_summary(results: list[dict]) -> dict:
    decisions = [
        decision
        for result in results
        for decision in result["snapshot"].get("decisions", [])
    ]
    model_decisions = [
        decision for decision in decisions
        if not decision.get("calendar_preempted_base")
    ]
    controller_decisions = [
        decision for decision in decisions
        if decision.get("calendar_preempted_base")
    ]
    timed_model_decisions = [
        decision for decision in model_decisions
        if decision.get("server_latency_ms") is not None
    ]
    return {
        "total_decisions": len(decisions),
        "model_decisions": len(model_decisions),
        "controller_decisions": len(controller_decisions),
        "controller_reasons": {
            reason: sum(
                decision.get("calendar_specialist_reason") == reason
                for decision in controller_decisions
            )
            for reason in sorted({
                decision.get("calendar_specialist_reason")
                for decision in controller_decisions
            })
        },
        "mean_model_decision_latency_ms": (
            statistics.fmean(decision["latency_ms"] for decision in model_decisions)
            if model_decisions else None
        ),
        "mean_server_latency_ms": (
            statistics.fmean(
                decision["server_latency_ms"] for decision in timed_model_decisions
            )
            if timed_model_decisions else None
        ),
        "mean_transport_overhead_ms": (
            statistics.fmean(
                decision["transport_overhead_ms"] for decision in timed_model_decisions
            )
            if timed_model_decisions else None
        ),
        "model_input_tokens": sum(
            decision.get("usage", {}).get("input_tokens", 0) or 0
            for decision in model_decisions
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--clm-model", required=True)
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--max-seconds", type=float, default=75)
    parser.add_argument("--max-actions", type=int, default=55)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    config = model_config("clm", args.clm_url, args.clm_model)
    results = {"pooled": [], "pooled_preemptive": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        order = (
            ("pooled", "pooled_preemptive")
            if index % 2 == 0
            else ("pooled_preemptive", "pooled")
        )
        for variant in order:
            chooser = make_calendar_composite_chooser(
                config,
                "exact",
                DEFAULT_PROMPTS,
                preemptive=variant == "pooled_preemptive",
            )
            folder = args.output / task["id"] / variant
            folder.mkdir(parents=True, exist_ok=True)
            results[variant].append(run_task(
                task,
                config,
                DEFAULT_PROMPTS,
                folder / "result.json",
                f"{task['id']}:{variant}",
                round(args.max_seconds * 1000),
                args.max_actions,
                chooser,
                field_text_override=make_task_field_text(task, airport_codes=True),
            ))

    summary = {
        "protocol": {
            "model": args.clm_model,
            "calendar_model": "exact",
            "pooled_transport": True,
            "optimized_change": "preemptive deterministic calendar routing",
            "text_helper": "exact-airport-code-field-helper",
            "browser_context": "fresh incognito context per trial",
            "run_order": "alternating pooled-first/preemptive-first",
            "routes": tasks,
        },
        **{
            variant: {
                **_variant_summary(variant_results),
                **_decision_summary(variant_results),
            }
            for variant, variant_results in results.items()
        },
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "pooled_success": pooled["success"],
                "pooled_preemptive_success": optimized["success"],
                "pooled_checks": pooled["verification"]["checks"],
                "pooled_preemptive_checks": optimized["verification"]["checks"],
            }
            for task, pooled, optimized in zip(
                tasks,
                results["pooled"],
                results["pooled_preemptive"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
