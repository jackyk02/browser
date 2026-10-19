"""Evaluate CLM checkpoints on a fixed typed-choice file with source breakdowns."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

import httpx


def _site(row: dict) -> str:
    if row.get("cotrain_source") == "mind2web_website_holdout":
        return f"mind2web:{row.get('mind2web_website', 'unknown')}"
    task_id = str(row.get("task_id", ""))
    if task_id.startswith("booking-"):
        return "booking"
    if task_id.startswith("expedia-"):
        return "expedia"
    return "google_flights"


def _aggregate(items: list[dict]) -> dict:
    if not items:
        return {"rows": 0, "correct": 0, "accuracy": None, "task_exact": None}
    tasks: dict[str, list[bool]] = defaultdict(list)
    for item in items:
        tasks[item["task_id"]].append(bool(item["correct"]))
    return {
        "rows": len(items),
        "correct": sum(item["correct"] for item in items),
        "accuracy": sum(item["correct"] for item in items) / len(items),
        "tasks": len(tasks),
        "task_exact": sum(all(values) for values in tasks.values()) / len(tasks),
        "mean_server_ms": statistics.fmean(item["server_ms"] for item in items),
        "median_server_ms": statistics.median(item["server_ms"] for item in items),
    }


def evaluate(data: Path, endpoint: str, models: list[str], output: Path) -> dict:
    rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    report = {"data": str(data.resolve()), "models": {}, "rows": {}}
    with httpx.Client(timeout=180) as client:
        for model in models:
            results = []
            for index, row in enumerate(rows):
                started = time.perf_counter()
                response = client.post(endpoint, json={
                    "model": model,
                    "state": json.loads(row["state"]),
                    "questions": json.loads(row["questions"]),
                })
                wall_ms = (time.perf_counter() - started) * 1000
                response.raise_for_status()
                payload = response.json()
                predicted = str(payload["answers"]["action"]["choice"])
                expected = str(json.loads(row["gold"])["action"]["label"])
                results.append({
                    "id": row["id"],
                    "task_id": row["task_id"],
                    "source": row.get("cotrain_source"),
                    "site": _site(row),
                    "domain": row.get("mind2web_domain"),
                    "operation": row.get("mind2web_operation"),
                    "expected": expected,
                    "predicted": predicted,
                    "correct": predicted == expected,
                    "server_ms": float(response.headers.get("x-clm-latency-ms", wall_ms)),
                    "wall_ms": wall_ms,
                })
                if (index + 1) % 100 == 0:
                    print(f"{model}: {index + 1}/{len(rows)}", flush=True)
            groups = {
                "all": results,
                "flights": [item for item in results if not item["site"].startswith("mind2web:")],
                "mind2web": [item for item in results if item["site"].startswith("mind2web:")],
            }
            for site in sorted({item["site"] for item in results}):
                groups[site] = [item for item in results if item["site"] == site]
            for operation in sorted({item["operation"] for item in results if item["operation"]}):
                groups[f"mind2web_operation:{operation}"] = [
                    item for item in results if item["operation"] == operation
                ]
            report["models"][model] = {
                name: _aggregate(items) for name, items in groups.items()
            }
            report["rows"][model] = results
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate(args.data, args.endpoint, args.models, args.output)
    print(json.dumps(report["models"], indent=2))


if __name__ == "__main__":
    main()
