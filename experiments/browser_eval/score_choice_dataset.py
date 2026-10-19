"""Replay typed-choice rows through a System One endpoint with step-level diagnostics."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import httpx


def score(data: Path, endpoint: str, model: str, output: Path) -> dict:
    rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    scored = []
    correct = Counter()
    totals = Counter()
    operation_confusion = Counter()
    first_error: dict[str, dict] = {}
    exact_rows = Counter()
    task_rows = Counter()
    task_exact_rows = Counter()
    with httpx.Client(timeout=120) as client:
        for row in rows:
            response = client.post(
                endpoint,
                json={
                    "model": model,
                    "state": json.loads(row["state"]),
                    "questions": json.loads(row["questions"]),
                },
            )
            response.raise_for_status()
            answers = response.json()["answers"]
            gold = json.loads(row["gold"])
            comparisons = {}
            for question_id, expected in gold.items():
                expected_label = str(expected["label"])
                predicted = str(answers[question_id]["choice"])
                ok = predicted == expected_label
                totals[question_id] += 1
                correct[question_id] += ok
                comparisons[question_id] = {
                    "gold": expected_label,
                    "predicted": predicted,
                    "correct": ok,
                    "confidence": answers[question_id].get("confidence"),
                    "probabilities": answers[question_id].get("probabilities"),
                }
                if question_id == "operation":
                    operation_confusion[(expected_label, predicted)] += 1
            item = {
                "id": row["id"],
                "task_id": row["task_id"],
                "step_idx": row["step_idx"],
                "comparisons": comparisons,
            }
            scored.append(item)
            row_exact = all(value["correct"] for value in comparisons.values())
            exact_rows["correct" if row_exact else "incorrect"] += 1
            task_rows[row["task_id"]] += 1
            task_exact_rows[row["task_id"]] += row_exact
            if not row_exact:
                first_error.setdefault(row["task_id"], item)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(row) + "\n" for row in scored))
    all_correct = sum(correct.values())
    all_total = sum(totals.values())
    exact_tasks = {
        task_id: task_exact_rows[task_id] == total
        for task_id, total in task_rows.items()
    }
    summary = {
        "model": model,
        "rows": len(rows),
        "accuracy": all_correct / max(1, all_total),
        "exact_row_accuracy": exact_rows["correct"] / max(1, len(rows)),
        "exact_task_success_rate": sum(exact_tasks.values()) / max(1, len(exact_tasks)),
        "exact_tasks": exact_tasks,
        "per_question": {
            key: correct[key] / total for key, total in sorted(totals.items())
        },
        "operation_confusion": {
            f"{gold} -> {predicted}": count
            for (gold, predicted), count in sorted(operation_confusion.items())
        },
        "first_error": {
            task_id: {
                "step_idx": item["step_idx"],
                "comparisons": item["comparisons"],
            }
            for task_id, item in sorted(first_error.items())
        },
    }
    output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(score(args.data, args.endpoint, args.model, args.output), indent=2))


if __name__ == "__main__":
    main()
