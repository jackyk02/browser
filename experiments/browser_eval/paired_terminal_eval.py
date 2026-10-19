"""Compare the conditional Flights stack with and without the terminal specialist."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .collect_recovery import make_task_field_text
from .paired_airport_eval import _load_routes, _variant_summary
from .paired_progress_eval import _chooser, _specialist_summary
from .protocol import DEFAULT_PROMPTS
from .runner import load_env, model_config, run_task
from .terminal_composite import make_terminal_composite_chooser


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--base-model", default="clm-browser-qwen12-weight4-epoch1")
    parser.add_argument("--airport-model", default="clm-airport-goal-r14")
    parser.add_argument("--field-model", default="clm-field-standard-r19")
    parser.add_argument("--progress-model", default="clm-progress-standard-r21")
    parser.add_argument("--terminal-model", required=True)
    parser.add_argument("--calendar-model", default="exact")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=55)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    tasks = _load_routes(args.routes)
    config = model_config("clm", args.clm_url, args.base_model)
    results = {"conditional": [], "conditional_terminal": []}
    args.output.mkdir(parents=True, exist_ok=True)

    for index, task in enumerate(tasks):
        order = (
            ("conditional", "conditional_terminal")
            if index % 2 == 0
            else ("conditional_terminal", "conditional")
        )
        for variant in order:
            chooser = _chooser(
                config,
                args.calendar_model,
                args.airport_model,
                args.field_model,
                args.progress_model,
            )
            if variant == "conditional_terminal":
                chooser = make_terminal_composite_chooser(
                    config,
                    args.terminal_model,
                    DEFAULT_PROMPTS,
                    chooser,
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
            "airport_model": args.airport_model,
            "field_model": args.field_model,
            "progress_model": args.progress_model,
            "terminal_model": args.terminal_model,
            "calendar_model": args.calendar_model,
            "text_helper": "exact-airport-code-field-helper",
            "run_order": "alternating conditional-first/terminal-first",
            "routes": tasks,
        },
        "conditional": _variant_summary(results["conditional"]),
        "conditional_terminal": _variant_summary(results["conditional_terminal"]),
        "terminal_specialist": _specialist_summary(
            results["conditional_terminal"], "terminal",
        ),
        "paired_outcomes": [
            {
                "task_id": task["id"],
                "conditional_success": base["success"],
                "terminal_success": terminal["success"],
                "conditional_checks": base["verification"]["checks"],
                "terminal_checks": terminal["verification"]["checks"],
            }
            for task, base, terminal in zip(
                tasks,
                results["conditional"],
                results["conditional_terminal"],
                strict=True,
            )
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
