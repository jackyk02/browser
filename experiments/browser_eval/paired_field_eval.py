"""Compare the airport composite with and without the flight-field specialist."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .airport_composite import make_airport_composite_chooser
from .calendar_composite import make_calendar_composite_chooser
from .collect_recovery import make_task_field_text
from .field_composite import make_field_composite_chooser
from .paired_airport_eval import _load_routes, _variant_summary
from .protocol import DEFAULT_PROMPTS
from .runner import load_env, model_config, run_task


def _chooser(
    config,
    calendar_model: str,
    airport_model: str,
    field_model: str | None,
    field_goal_conditioned: bool,
):
    chooser = make_calendar_composite_chooser(config, calendar_model, DEFAULT_PROMPTS)
    if field_model:
        chooser = make_field_composite_chooser(
            config,
            field_model,
            DEFAULT_PROMPTS,
            chooser,
            goal_conditioned=field_goal_conditioned,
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
    parser.add_argument("--field-model", default="clm-field-goal-r17")
    parser.add_argument("--field-goal-conditioned", action="store_true")
    parser.add_argument("--calendar-model", default="exact")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=75)
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    config = model_config("clm", args.clm_url, args.base_model)
    results = {"airport": [], "airport_field": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        order = ("airport", "airport_field") if index % 2 == 0 else (
            "airport_field", "airport"
        )
        for variant in order:
            chooser = _chooser(
                config,
                args.calendar_model,
                args.airport_model,
                args.field_model if variant == "airport_field" else None,
                args.field_goal_conditioned,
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

    field_decisions = [
        decision
        for result in results["airport_field"]
        for decision in result["snapshot"].get("decisions", [])
        if decision.get("field_specialist_used")
    ]
    summary = {
        "protocol": {
            "base_model": args.base_model,
            "airport_model": args.airport_model,
            "field_model": args.field_model,
            "field_goal_conditioned": args.field_goal_conditioned,
            "calendar_model": args.calendar_model,
            "text_helper": "exact-airport-code-field-helper",
            "run_order": "alternating airport-first/airport-field-first",
            "routes": tasks,
        },
        "airport": _variant_summary(results["airport"]),
        "airport_field": _variant_summary(results["airport_field"]),
        "field_specialist": {
            "uses": len(field_decisions),
            "changed_base_target": sum(
                decision.get("field_base_target") != decision.get("target")
                for decision in field_decisions
            ),
        },
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "airport_success": airport["success"],
                "airport_field_success": airport_field["success"],
                "airport_checks": airport["verification"]["checks"],
                "airport_field_checks": airport_field["verification"]["checks"],
            }
            for task, airport, airport_field in zip(
                tasks,
                results["airport"],
                results["airport_field"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
