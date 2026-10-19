"""Evaluate Jev as a measured fallback for low-confidence joint CLM choices."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from pathlib import Path

import httpx

from .runner import load_env


def _selected_action(answers: dict) -> str:
    operation = str(answers["operation"]["choice"])
    target_answer = answers.get(operation.casefold() + "_target")
    return f"{operation}:{target_answer['choice']}" if target_answer else operation


def _jev_predictions(data: Path, endpoint: str, model: str, api_key: str) -> dict[str, dict]:
    rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    predictions = {}
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(http2=True, timeout=60) as client:
        for row in rows:
            started = time.perf_counter()
            response = client.post(endpoint, headers=headers, json={
                "model": model,
                "state": json.loads(row["state"]),
                "questions": json.loads(row["questions"]),
            })
            wall_ms = (time.perf_counter() - started) * 1000
            response.raise_for_status()
            predicted = _selected_action(response.json()["answers"])
            gold_answers = {
                question: {"choice": answer["label"]}
                for question, answer in json.loads(row["gold"]).items()
            }
            gold = _selected_action(gold_answers)
            predictions[row["id"]] = {
                "predicted": predicted,
                "gold": gold,
                "correct": predicted == gold,
                "wall_ms": wall_ms,
            }
    return predictions


def analyze(
    data: Path,
    confidence_report: Path,
    endpoint: str,
    model: str,
    api_key: str,
    output: Path,
) -> dict:
    confidence = json.loads(confidence_report.read_text())
    clm_rows = confidence["rows"]
    jev = _jev_predictions(data, endpoint, model, api_key)
    items = []
    for row in clm_rows:
        source_id = row["id"].removesuffix(":joint-action-v1")
        items.append({
            **row,
            "source_id": source_id,
            "jev_correct": jev[source_id]["correct"],
            "jev_predicted": jev[source_id]["predicted"],
            "jev_wall_ms": jev[source_id]["wall_ms"],
        })
    ordered = sorted(items, key=lambda item: item["margin"])
    curves = []
    for fallback_rows in (0, 7, 14, 21, 28, 35, 70):
        fallback_ids = {item["id"] for item in ordered[:fallback_rows]}
        correct = sum(
            item["jev_correct"] if item["id"] in fallback_ids else item["correct"]
            for item in items
        )
        fallback_items = [item for item in items if item["id"] in fallback_ids]
        curves.append({
            "fallback_rows": fallback_rows,
            "fallback_fraction": fallback_rows / len(items),
            "hybrid_accuracy": correct / len(items),
            "clm_errors_sent_to_jev": sum(not item["correct"] for item in fallback_items),
            "jev_errors_introduced_on_clm_correct_rows": sum(
                item["correct"] and not item["jev_correct"] for item in fallback_items
            ),
            "mean_incremental_jev_wall_ms_per_decision": (
                statistics.fmean(item["jev_wall_ms"] for item in fallback_items)
                * fallback_rows / len(items)
                if fallback_items else 0.0
            ),
            "maximum_clm_margin_sent_to_jev": (
                max(item["margin"] for item in fallback_items) if fallback_items else None
            ),
        })

    report = {
        "protocol": {
            "data": str(data.resolve()),
            "confidence_report": str(confidence_report.resolve()),
            "jev_endpoint": endpoint,
            "jev_model": model,
            "rows": len(items),
            "selection": "lowest joint-CLM top1-minus-top2 margin first",
            "latency_note": (
                "Jev wall time is request/response latency from this Mac and is added only on "
                "fallback decisions; CLM server compute is reported separately in the confidence report."
            ),
        },
        "summary": {
            "clm_accuracy": sum(item["correct"] for item in items) / len(items),
            "jev_accuracy": sum(item["jev_correct"] for item in items) / len(items),
            "mean_jev_wall_ms": statistics.fmean(item["jev_wall_ms"] for item in items),
            "median_jev_wall_ms": statistics.median(item["jev_wall_ms"] for item in items),
            "mean_clm_server_ms": statistics.fmean(item["server_ms"] for item in items),
        },
        "fallback_curve": curves,
        "rows": items,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--confidence-report", type=Path, required=True)
    parser.add_argument("--endpoint", default="https://api.typesafe.ai/v1/systemone")
    parser.add_argument("--model", default="jev-latest")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    load_env(args.env_file)
    api_key = os.environ.get("TYPESAFE_API_KEY")
    if not api_key:
        raise RuntimeError("TYPESAFE_API_KEY is required")
    report = analyze(
        args.data,
        args.confidence_report,
        args.endpoint,
        args.model,
        api_key,
        args.output,
    )
    print(json.dumps({key: value for key, value in report.items() if key != "rows"}, indent=2))


if __name__ == "__main__":
    main()
