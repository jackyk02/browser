"""Evaluate round-trip CLM from a deliberately incorrect One way start state."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from .manual_roundtrip import run
from .runner import load_env, model_config

TASKS = [
    {
        "id": "roundtrip-oneway-austin-denver",
        "kind": "google_flights_roundtrip",
        "origin": "Austin",
        "destination": "Denver",
        "departure": "2026-11-06",
        "return": "2026-11-10",
        "case": "near-date ordinary cities",
    },
    {
        "id": "roundtrip-oneway-montreal-orlando",
        "kind": "google_flights_roundtrip",
        "origin": "Montreal",
        "destination": "Orlando",
        "departure": "2026-11-20",
        "return": "2026-11-25",
        "case": "near-date international cities",
    },
    {
        "id": "roundtrip-oneway-phoenix-atlanta",
        "kind": "google_flights_roundtrip",
        "origin": "Phoenix",
        "destination": "Atlanta",
        "departure": "2026-12-03",
        "return": "2026-12-09",
        "case": "one-month calendar navigation",
    },
    {
        "id": "roundtrip-oneway-edinburgh-berlin",
        "kind": "google_flights_roundtrip",
        "origin": "Edinburgh",
        "destination": "Berlin",
        "departure": "2027-01-11",
        "return": "2027-01-16",
        "case": "multi-month calendar navigation",
    },
    {
        "id": "roundtrip-oneway-tokyo-seoul",
        "kind": "google_flights_roundtrip",
        "origin": "Tokyo",
        "destination": "Seoul",
        "departure": "2027-02-04",
        "return": "2027-02-10",
        "case": "multi-airport cities and long calendar navigation",
    },
    {
        "id": "roundtrip-oneway-jfk-lhr",
        "kind": "google_flights_roundtrip",
        "origin": "New York (JFK)",
        "destination": "London (LHR)",
        "departure": "2027-03-08",
        "return": "2027-03-15",
        "case": "exact airport codes and long calendar navigation",
    },
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8109")
    parser.add_argument("--unified-flight-model", default="clm-browser-roundtrip-r138")
    parser.add_argument("--max-seconds", type=float, default=45)
    parser.add_argument("--max-actions", type=int, default=50)
    parser.add_argument(
        "--goal-conditioned-trip-type",
        action="store_true",
        help="Use the matched ticket-type candidate representation",
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--skip-task-id",
        action="append",
        default=[],
        help="Skip a task already completed elsewhere",
    )
    args = parser.parse_args()

    load_env(args.env_file)
    config = model_config("clm", args.clm_url, args.unified_flight_model)
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in TASKS:
        if task["id"] in set(args.skip_task_id):
            continue
        path = args.output / f"{task['id'].removeprefix('roundtrip-oneway-')}.json"
        result = run(
            task,
            config,
            args.unified_flight_model,
            path,
            args.max_seconds,
            args.max_actions,
            unified=True,
            initial_ticket_type="One way",
            goal_conditioned_trip_type=args.goal_conditioned_trip_type,
        )
        results.append(result)
        print(json.dumps({
            "task": task["id"],
            "case": task["case"],
            "success": result["success"],
            "checks": result["verification"]["checks"],
            "metrics": result["metrics"],
            "error": result["error"],
        }), flush=True)

    latencies = [
        result["metrics"]["mean_decision_latency_ms"]
        for result in results
        if result["metrics"]["mean_decision_latency_ms"] is not None
    ]
    elapsed = [result["metrics"]["end_to_end_ms"] for result in results]
    summary = {
        "model": args.unified_flight_model,
        "controlled_initial_state": "One way",
        "policy_goal": "Round trip",
        "goal_conditioned_trip_type": args.goal_conditioned_trip_type,
        "tasks_run": len(results),
        "strict_successes": sum(result["success"] for result in results),
        "strict_success_rate": (
            sum(result["success"] for result in results) / len(results) if results else None
        ),
        "ticket_type_repaired": sum(
            result["verification"]["checks"]["round_trip"] for result in results
        ),
        "query_submitted": sum(
            all(
                result["verification"]["checks"][name]
                for name in (
                    "search_page",
                    "round_trip",
                    "origin",
                    "destination",
                    "departure",
                    "return",
                    "both_dates_in_url",
                )
            )
            for result in results
        ),
        "mean_of_task_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
        "mean_end_to_end_ms": statistics.fmean(elapsed) if elapsed else None,
        "tasks": [
            {
                "id": result["task"]["id"],
                "case": result["task"]["case"],
                "success": result["success"],
                "checks": result["verification"]["checks"],
                "metrics": result["metrics"],
                "error": result["error"],
            }
            for result in results
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
