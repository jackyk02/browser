"""Compare the original and joint-action CLM protocols on identical held-out rows."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path

import httpx

from .build_joint_action_dataset import joint_action_row


def _request(client: httpx.Client, endpoint: str, model: str, row: dict) -> dict:
    started = time.perf_counter()
    response = client.post(endpoint, json={
        "model": model,
        "state": json.loads(row["state"]),
        "questions": json.loads(row["questions"]),
    })
    wall_ms = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    return {
        "answers": response.json()["answers"],
        "server_ms": float(response.headers["x-clm-latency-ms"]),
        "wall_ms": wall_ms,
    }


def _correct(row: dict, answers: dict) -> bool:
    return all(
        str(answers[question]["choice"]) == str(expected["label"])
        for question, expected in json.loads(row["gold"]).items()
    )


def _summary(items: list[dict]) -> dict:
    return {
        "rows": len(items),
        "accuracy": sum(item["correct"] for item in items) / len(items),
        "mean_server_ms": statistics.fmean(item["server_ms"] for item in items),
        "median_server_ms": statistics.median(item["server_ms"] for item in items),
        "mean_wall_ms": statistics.fmean(item["wall_ms"] for item in items),
        "median_wall_ms": statistics.median(item["wall_ms"] for item in items),
        "per_operation": {
            operation: {
                "rows": len(group),
                "accuracy": sum(item["correct"] for item in group) / len(group),
                "mean_server_ms": statistics.fmean(item["server_ms"] for item in group),
            }
            for operation in sorted({item["operation"] for item in items})
            if (group := [item for item in items if item["operation"] == operation])
        },
    }


def compare(
    data: Path,
    endpoint: str,
    original_model: str,
    joint_model: str,
    output: Path,
) -> dict:
    source_rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    pairs = [(row, converted) for row in source_rows if (converted := joint_action_row(row))]
    results = {"original": [], "joint": []}
    confusion = Counter()
    with httpx.Client(timeout=120) as client:
        for index, (source, joint) in enumerate(pairs):
            variants = (
                (("original", original_model, source), ("joint", joint_model, joint))
                if index % 2 == 0
                else (("joint", joint_model, joint), ("original", original_model, source))
            )
            operation = str(json.loads(source["gold"])["operation"]["label"])
            for name, model, row in variants:
                response = _request(client, endpoint, model, row)
                correct = _correct(row, response["answers"])
                item = {
                    "id": source["id"],
                    "task_id": source["task_id"],
                    "operation": operation,
                    "correct": correct,
                    "server_ms": response["server_ms"],
                    "wall_ms": round(response["wall_ms"], 3),
                }
                if name == "joint":
                    predicted = str(response["answers"]["action"]["choice"])
                    gold = str(json.loads(row["gold"])["action"]["label"])
                    item.update(gold=gold, predicted=predicted)
                    if not correct:
                        confusion[f"{gold} -> {predicted}"] += 1
                results[name].append(item)

    report = {
        "protocol": {
            "data": str(data.resolve()),
            "endpoint": endpoint,
            "original_model": original_model,
            "joint_model": joint_model,
            "rows": len(pairs),
            "run_order": "alternating original-first and joint-first",
        },
        "original": _summary(results["original"]),
        "joint": _summary(results["joint"]),
        "joint_confusion": dict(confusion.most_common()),
        "rows": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--original-model", required=True)
    parser.add_argument("--joint-model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare(
        args.data,
        args.endpoint,
        args.original_model,
        args.joint_model,
        args.output,
    )
    print(json.dumps({
        "protocol": report["protocol"],
        "original": report["original"],
        "joint": report["joint"],
        "joint_confusion": report["joint_confusion"],
    }, indent=2))


if __name__ == "__main__":
    main()
