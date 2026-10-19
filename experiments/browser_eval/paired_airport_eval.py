"""Run paired base/composite Google Flights trials on an explicit manual route list."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from .airport_composite import make_airport_composite_chooser
from .calendar_composite import make_calendar_composite_chooser
from .collect_recovery import make_task_field_text
from .protocol import DEFAULT_PROMPTS
from .runner import load_env, load_tasks, model_config, run_task


def _task_id(route: dict) -> str:
    text = f"paired-{route['origin']}-{route['destination']}-{route['date']}".casefold()
    return "".join(character if character.isalnum() else "-" for character in text).strip("-")


def _load_routes(path: Path) -> list[dict]:
    routes = json.loads(path.read_text())["routes"]
    sealed = {
        (task["origin"].casefold(), task["destination"].casefold(), task["date"]): task
        for task in load_tasks()
        if task["split"] in {"eval", "final_eval"}
    }
    tasks = []
    for route in routes:
        key = (route["origin"].casefold(), route["destination"].casefold(), route["date"])
        if key in sealed:
            match = sealed[key]
            raise ValueError(f"Route is sealed as {match['split']}: {match['id']}")
        tasks.append({
            "id": _task_id(route),
            "kind": "google_flights",
            "split": "manual",
            **route,
        })
    if len({task["id"] for task in tasks}) != len(tasks):
        raise ValueError("Paired evaluation route IDs must be unique")
    return tasks


def _variant_summary(results: list[dict]) -> dict:
    evaluated = [
        result for result in results if result["metrics"]["decision_count"] > 0
    ]
    decisions = sum(result["metrics"]["decision_count"] for result in evaluated)
    decision_time = sum(
        result["metrics"]["mean_decision_latency_ms"] * result["metrics"]["decision_count"]
        for result in evaluated
    )
    return {
        "tasks": len(results),
        "evaluated_tasks": len(evaluated),
        "infrastructure_errors": len(results) - len(evaluated),
        "successes": sum(result["success"] for result in evaluated),
        "task_success_rate": (
            sum(result["success"] for result in evaluated) / max(1, len(evaluated))
        ),
        "decision_count": decisions,
        "decision_weighted_mean_latency_ms": decision_time / max(1, decisions),
        "median_task_decision_latency_ms": (
            statistics.median(
                result["metrics"]["median_decision_latency_ms"] for result in evaluated
            )
            if evaluated
            else None
        ),
        "mean_end_to_end_ms": (
            statistics.fmean(result["metrics"]["end_to_end_ms"] for result in evaluated)
            if evaluated
            else None
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--base-model", default="clm-browser-qwen12-weight4-epoch1")
    parser.add_argument("--airport-model", default="clm-airport-goal-r14")
    parser.add_argument("--calendar-model", default="exact")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=75)
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    config = model_config("clm", args.clm_url, args.base_model)
    results = {"base": [], "composite": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        order = ("base", "composite") if index % 2 == 0 else ("composite", "base")
        for variant in order:
            calendar = make_calendar_composite_chooser(
                config,
                args.calendar_model,
                DEFAULT_PROMPTS,
            )
            chooser = (
                calendar
                if variant == "base"
                else make_airport_composite_chooser(
                    config,
                    args.airport_model,
                    DEFAULT_PROMPTS,
                    calendar,
                )
            )
            folder = args.output / task["id"] / variant
            folder.mkdir(parents=True, exist_ok=True)
            result = run_task(
                task,
                config,
                DEFAULT_PROMPTS,
                folder / "result.json",
                f"{task['id']}:{variant}",
                round(args.max_seconds * 1000),
                args.max_actions,
                chooser,
                field_text_override=make_task_field_text(task, airport_codes=True),
            )
            results[variant].append(result)

    composite_decisions = [
        decision
        for result in results["composite"]
        for decision in result["snapshot"].get("decisions", [])
        if decision.get("airport_specialist_used")
    ]
    summary = {
        "protocol": {
            "base_model": args.base_model,
            "airport_model": args.airport_model,
            "calendar_model": args.calendar_model,
            "text_helper": "exact-airport-code-field-helper",
            "run_order": "alternating base-first/composite-first",
            "routes": tasks,
        },
        "base": _variant_summary(results["base"]),
        "composite": _variant_summary(results["composite"]),
        "airport_specialist": {
            "uses": len(composite_decisions),
            "changed_base_target": sum(
                decision.get("airport_base_target") != decision.get("target")
                for decision in composite_decisions
            ),
        },
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "base_success": base["success"],
                "composite_success": composite["success"],
                "base_checks": base["verification"]["checks"],
                "composite_checks": composite["verification"]["checks"],
            }
            for task, base, composite in zip(
                tasks,
                results["base"],
                results["composite"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
