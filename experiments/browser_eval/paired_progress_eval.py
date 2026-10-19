"""Compare the field composite with and without the Flights progress specialist."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .airport_composite import make_airport_composite_chooser
from .calendar_composite import make_calendar_composite_chooser
from .collect_recovery import make_task_field_text
from .field_composite import make_field_composite_chooser
from .paired_airport_eval import _load_routes, _variant_summary
from .progress_composite import make_progress_composite_chooser
from .protocol import DEFAULT_PROMPTS
from .runner import load_env, model_config, run_task


def _specialist_summary(results: list[dict], prefix: str) -> dict:
    decisions = [
        decision
        for result in results
        for decision in result["snapshot"].get("decisions", [])
    ]
    used = [decision for decision in decisions if decision.get(f"{prefix}_specialist_used")]
    return {
        "uses": len(used),
        "changed_base_target": sum(
            decision.get(f"{prefix}_base_target") != decision.get("target")
            for decision in used
        ),
        "routing_reasons": dict(sorted(Counter(
            decision.get(f"{prefix}_specialist_reason", "unrecorded")
            for decision in decisions
        ).items())),
    }


def _chooser(config, calendar_model, airport_model, field_model, progress_model=None):
    chooser = make_calendar_composite_chooser(config, calendar_model, DEFAULT_PROMPTS)
    chooser = make_field_composite_chooser(
        config,
        field_model,
        DEFAULT_PROMPTS,
        chooser,
        goal_conditioned=False,
    )
    if progress_model:
        chooser = make_progress_composite_chooser(
            config,
            progress_model,
            DEFAULT_PROMPTS,
            chooser,
        )
    return make_airport_composite_chooser(
        config,
        airport_model,
        DEFAULT_PROMPTS,
        chooser,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--base-model", default="clm-browser-qwen12-weight4-epoch1")
    parser.add_argument("--airport-model", default="clm-airport-goal-r14")
    parser.add_argument("--field-model", default="clm-field-standard-r19")
    parser.add_argument("--progress-model", required=True)
    parser.add_argument("--calendar-model", default="exact")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=75)
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    config = model_config("clm", args.clm_url, args.base_model)
    results = {"field": [], "field_progress": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        order = ("field", "field_progress") if index % 2 == 0 else (
            "field_progress", "field"
        )
        for variant in order:
            chooser = _chooser(
                config,
                args.calendar_model,
                args.airport_model,
                args.field_model,
                args.progress_model if variant == "field_progress" else None,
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

    summary = {
        "protocol": {
            "base_model": args.base_model,
            "airport_model": args.airport_model,
            "field_model": args.field_model,
            "progress_model": args.progress_model,
            "calendar_model": args.calendar_model,
            "text_helper": "exact-airport-code-field-helper",
            "run_order": "alternating field-first/field-progress-first",
            "routes": tasks,
        },
        "field": _variant_summary(results["field"]),
        "field_progress": _variant_summary(results["field_progress"]),
        "field_specialist": {
            variant: _specialist_summary(variant_results, "field")
            for variant, variant_results in results.items()
        },
        "progress_specialist": _specialist_summary(results["field_progress"], "progress"),
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "field_success": field["success"],
                "field_progress_success": field_progress["success"],
                "field_checks": field["verification"]["checks"],
                "field_progress_checks": field_progress["verification"]["checks"],
            }
            for task, field, field_progress in zip(
                tasks,
                results["field"],
                results["field_progress"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
