"""Reapply the current independent verifier to previously recorded browser traces."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from .runner import load_tasks, verify_flights


def rescore(folder: Path) -> dict:
    results = []
    catalog = {task["id"]: task for task in load_tasks()}
    for path in sorted(folder.glob("flights-*.json")):
        result = json.loads(path.read_text())
        result["task"] = catalog.get(result["task"]["id"], result["task"])
        result["trial_id"] = result.get("trial_id", path.stem)
        verification = verify_flights(
            result["snapshot"]["page"], result["task"], result["snapshot"].get("history")
        )
        progress = sum(verification["checks"].values()) / max(1, len(verification["checks"]))
        result["verification"] = verification
        result["success"] = verification["passed"]
        result["progress"] = progress
        result["score"] = 1.0 if verification["passed"] else 0.1 * progress
        path.write_text(json.dumps(result, indent=2))
        results.append(result)

    if not results:
        raise ValueError(f"No traces found in {folder}")
    decision_latencies = [
        result["metrics"]["mean_decision_latency_ms"]
        for result in results
        if result["metrics"]["mean_decision_latency_ms"] is not None
    ]
    summary = {
        "model": results[0]["model"]["name"],
        "split": results[0]["task"]["split"],
        "trials": len(results),
        "successes": sum(result["success"] for result in results),
        "task_success_rate": sum(result["success"] for result in results) / len(results),
        "mean_decision_latency_ms": statistics.fmean(decision_latencies) if decision_latencies else None,
        "mean_end_to_end_ms": statistics.fmean(
            result["metrics"]["end_to_end_ms"] for result in results
        ),
    }
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(rescore(args.input), indent=2))


if __name__ == "__main__":
    main()
