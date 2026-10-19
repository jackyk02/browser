"""Measure whether a joint CLM score can identify its own decision errors."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from pathlib import Path

import httpx

from .build_joint_action_dataset import joint_action_row


def _choice_stats(probabilities: dict[str, float]) -> dict[str, float]:
    ordered = sorted((float(value) for value in probabilities.values()), reverse=True)
    top = ordered[0]
    second = ordered[1] if len(ordered) > 1 else 0.0
    entropy = -sum(value * math.log(value) for value in ordered if value > 0)
    return {"top_probability": top, "margin": top - second, "entropy": entropy}


def _auroc(items: list[dict], field: str, *, higher_is_correct: bool = True) -> float | None:
    correct = [item[field] for item in items if item["correct"]]
    errors = [item[field] for item in items if not item["correct"]]
    if not correct or not errors:
        return None
    wins = 0.0
    for positive in correct:
        for negative in errors:
            if positive == negative:
                wins += 0.5
            elif (positive > negative) == higher_is_correct:
                wins += 1
    return wins / (len(correct) * len(errors))


def _coverage_curve(items: list[dict], field: str, coverages: tuple[float, ...]) -> list[dict]:
    ordered = sorted(items, key=lambda item: item[field], reverse=True)
    result = []
    for requested in coverages:
        count = max(1, min(len(items), math.ceil(len(items) * requested)))
        retained = ordered[:count]
        result.append({
            "requested_coverage": requested,
            "rows": count,
            "actual_coverage": count / len(items),
            "accuracy": sum(item["correct"] for item in retained) / count,
            "minimum_score": retained[-1][field],
        })
    return result


def _error_capture_curve(items: list[dict], field: str) -> list[dict]:
    """Show how many errors a low-confidence fallback would intercept."""
    errors = sum(not item["correct"] for item in items)
    ordered = sorted(items, key=lambda item: item[field])
    points = []
    for fallback_fraction in (0.1, 0.2, 0.3, 0.4, 0.5):
        count = max(1, math.ceil(len(items) * fallback_fraction))
        fallback = ordered[:count]
        captured = sum(not item["correct"] for item in fallback)
        points.append({
            "fallback_rows": count,
            "fallback_fraction": count / len(items),
            "errors_captured": captured,
            "error_recall": captured / errors if errors else 0.0,
            "oracle_hybrid_accuracy": (
                sum(item["correct"] for item in items) + captured
            ) / len(items),
            "maximum_retained_score": fallback[-1][field],
        })
    return points


def analyze(data: Path, endpoint: str, model: str, output: Path) -> dict:
    source_rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    rows = [converted for row in source_rows if (converted := joint_action_row(row))]
    items = []
    with httpx.Client(timeout=120) as client:
        for row in rows:
            started = time.perf_counter()
            response = client.post(endpoint, json={
                "model": model,
                "state": json.loads(row["state"]),
                "questions": json.loads(row["questions"]),
            })
            wall_ms = (time.perf_counter() - started) * 1000
            response.raise_for_status()
            answer = response.json()["answers"]["action"]
            probabilities = answer["probabilities"]
            gold = str(json.loads(row["gold"])["action"]["label"])
            predicted = str(answer["choice"])
            items.append({
                "id": row["id"],
                "task_id": row["task_id"],
                "gold": gold,
                "predicted": predicted,
                "correct": predicted == gold,
                "server_ms": float(response.headers["x-clm-latency-ms"]),
                "wall_ms": wall_ms,
                "reported_confidence": float(answer.get("confidence", 0.0)),
                **_choice_stats(probabilities),
            })

    accuracy = sum(item["correct"] for item in items) / len(items)
    report = {
        "protocol": {
            "data": str(data.resolve()),
            "endpoint": endpoint,
            "model": model,
            "rows": len(items),
            "note": (
                "The fallback figures assume an oracle fixes every intercepted error; "
                "they are an upper bound, not a measured hybrid result."
            ),
        },
        "summary": {
            "accuracy": accuracy,
            "errors": sum(not item["correct"] for item in items),
            "mean_server_ms": statistics.fmean(item["server_ms"] for item in items),
            "median_server_ms": statistics.median(item["server_ms"] for item in items),
            "mean_wall_ms": statistics.fmean(item["wall_ms"] for item in items),
            "correct_mean_margin": statistics.fmean(
                item["margin"] for item in items if item["correct"]
            ),
            "error_mean_margin": statistics.fmean(
                item["margin"] for item in items if not item["correct"]
            ),
            "margin_auroc": _auroc(items, "margin"),
            "top_probability_auroc": _auroc(items, "top_probability"),
            "negative_entropy_auroc": _auroc(items, "entropy", higher_is_correct=False),
        },
        "selective_accuracy_by_margin": _coverage_curve(
            items, "margin", (0.25, 0.5, 0.75, 0.9, 1.0)
        ),
        "low_margin_fallback_upper_bound": _error_capture_curve(items, "margin"),
        "rows": items,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = analyze(args.data, args.endpoint, args.model, args.output)
    print(json.dumps({key: value for key, value in report.items() if key != "rows"}, indent=2))


if __name__ == "__main__":
    main()
