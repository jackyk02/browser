"""Compare two general CLM heads in fresh browser contexts on the same routes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .calendar_composite import (
    make_calendar_composite_chooser,
    make_exact_calendar_controller_chooser,
)
from .collect_recovery import make_task_field_text
from .joint_action import make_joint_action_chooser
from .paired_airport_eval import _load_routes, _variant_summary
from .protocol import DEFAULT_PROMPTS, make_chooser
from .runner import load_env, model_config, run_task


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--base-model", required=True)
    parser.add_argument("--candidate-model", required=True)
    parser.add_argument("--calendar-model", default="exact")
    parser.add_argument(
        "--candidate-joint-action",
        action="store_true",
        help="Use the one-question joint-action protocol for the candidate model",
    )
    parser.add_argument(
        "--preemptive-calendar",
        action="store_true",
        help="Apply the same exact calendar controller before both model policies",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=55)
    parser.add_argument(
        "--reverse-order",
        action="store_true",
        help="Invert the alternating model order for a counterbalanced repeat",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    configs = {
        "base": model_config("clm", args.clm_url, args.base_model),
        "candidate": model_config("clm", args.clm_url, args.candidate_model),
    }
    results = {"base": [], "candidate": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        base_first = index % 2 == 0
        if args.reverse_order:
            base_first = not base_first
        order = ("base", "candidate") if base_first else ("candidate", "base")
        for variant in order:
            config = configs[variant]
            base_chooser = (
                make_joint_action_chooser(config, DEFAULT_PROMPTS)
                if variant == "candidate" and args.candidate_joint_action
                else make_chooser(config, DEFAULT_PROMPTS)
            )
            if args.preemptive_calendar:
                if args.calendar_model != "exact":
                    parser.error("--preemptive-calendar currently requires --calendar-model exact")
                chooser = make_exact_calendar_controller_chooser(
                    base_chooser,
                    config,
                    DEFAULT_PROMPTS,
                )
            else:
                if variant == "candidate" and args.candidate_joint_action:
                    parser.error("joint action requires --preemptive-calendar with calendar evaluation")
                chooser = make_calendar_composite_chooser(
                    config,
                    args.calendar_model,
                    DEFAULT_PROMPTS,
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
            "base_model": args.base_model,
            "candidate_model": args.candidate_model,
            "calendar_model": args.calendar_model,
            "candidate_joint_action": args.candidate_joint_action,
            "preemptive_calendar": args.preemptive_calendar,
            "text_helper": "exact-airport-code-field-helper",
            "browser_context": "fresh incognito context per trial",
            "run_order": "alternating base-first/candidate-first",
            "reverse_order": args.reverse_order,
            "routes": tasks,
        },
        "base": _variant_summary(results["base"]),
        "candidate": _variant_summary(results["candidate"]),
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "base_success": base["success"],
                "candidate_success": candidate["success"],
                "base_checks": base["verification"]["checks"],
                "candidate_checks": candidate["verification"]["checks"],
            }
            for task, base, candidate in zip(
                tasks,
                results["base"],
                results["candidate"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
