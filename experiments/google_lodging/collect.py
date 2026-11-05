"""Collect verified Google lodging trajectories with the deterministic expert."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.browser_eval.protocol import ModelConfig
from experiments.browser_eval.runner import load_env

from .oracle import make_oracle_chooser
from .runner import load_tasks, run_task, verify


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("train", "dev"), default="train")
    parser.add_argument("--surface", choices=("hotels", "vacation_rentals"), action="append")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    load_env(args.env_file)
    tasks = [task for task in load_tasks() if task["split"] == args.split]
    if args.surface:
        tasks = [task for task in tasks if task["surface"] in set(args.surface)]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if not tasks:
        parser.error("no matching tasks")
    config = ModelConfig("verified-lodging-oracle", "local")
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        chooser = make_oracle_chooser(task, verify)
        results.append(
            run_task(
                task,
                config,
                args.output / f"{task['id']}.json",
                args.max_seconds,
                args.max_actions,
                chooser_override=chooser,
                policy_description="deterministic expert; exported only after independent verification",
            )
        )
    summary = {
        "split": args.split,
        "trials": len(results),
        "successes": sum(result["success"] for result in results),
        "all_verified": all(result["success"] for result in results),
        "results": [
            {
                "task_id": result["task"]["id"],
                "success": result["success"],
                "checks": result["verification"]["checks"],
                "error": result["error"],
                "actions": result["metrics"]["action_count"],
            }
            for result in results
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
