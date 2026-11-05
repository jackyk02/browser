"""Export only independently verified lodging trajectories as CLM choice rows.

Calendar-grid decisions are intentionally excluded: the experiment keeps the
released r166 calendar behavior fixed while comparing lodging-only and
Flights+lodging updates to the general browser policy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from experiments.browser_eval.export_successful import executed_decision_indices

from .runner import load_tasks


def _read_results(folders: list[Path], split: str) -> dict[str, dict]:
    results: dict[str, dict] = {}
    for folder in folders:
        for path in sorted(folder.glob("*.json")):
            try:
                result = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                continue
            task = result.get("task", {}) if isinstance(result, dict) else {}
            task_id = task.get("id")
            if result.get("success") and task.get("split") == split and task_id:
                results[task_id] = result
    return results


def _is_calendar_grid(row: dict) -> bool:
    state = json.loads(row["state"])
    return any(element.get("role") == "gridcell" for element in state.get("elements", []))


def _choice_rows(result: dict) -> list[dict]:
    decisions = result["snapshot"].get("decisions", [])
    rows = []
    trajectory_id = hashlib.sha256(result["task"]["id"].encode()).hexdigest()[:20]
    for step_idx, index in enumerate(executed_decision_indices(result, "verified-lodging-oracle")):
        decision = decisions[index]
        request = decision.get("model_request")
        if not request:
            raise ValueError("Executed lodging decision is missing model_request")
        question_id, question = next(iter(request["questions"].items()))
        answer = decision.get("raw_answers", {}).get(question_id, {})
        label = answer.get("choice") or decision.get("joint_action_label")
        if label not in question["criteria"]:
            raise ValueError(f"Missing selected choice {question_id}:{label}")
        rows.append(
            {
                "id": f"{trajectory_id}:{step_idx}",
                "workflow": "all",
                "state": json.dumps(request["state"], ensure_ascii=False),
                "questions": json.dumps(request["questions"], ensure_ascii=False),
                "gold": json.dumps({question_id: {"label": label}}, ensure_ascii=False),
                "task_id": result["task"]["id"],
                "trajectory_id": trajectory_id,
                "step_idx": step_idx,
            }
        )
    return rows


def _curate_rows(result: dict) -> list[dict]:
    curated = []
    kept_wait = False
    seen = set()
    for row in _choice_rows(result):
        if _is_calendar_grid(row):
            continue
        gold = json.loads(row["gold"])
        label = next(iter(gold.values()))["label"]
        if label == "WAIT":
            if kept_wait:
                continue
            kept_wait = True
        identity = (row["state"], row["questions"], row["gold"])
        if identity in seen:
            continue
        seen.add(identity)
        curated.append(row)
    return curated


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def export(train_inputs: list[Path], dev_inputs: list[Path], output: Path) -> dict:
    tasks = load_tasks()
    expected = {split: {task["id"] for task in tasks if task["split"] == split} for split in ("train", "dev")}
    selected = {
        "train": _read_results(train_inputs, "train"),
        "dev": _read_results(dev_inputs, "dev"),
    }
    for split in ("train", "dev"):
        missing = expected[split] - selected[split].keys()
        if missing:
            raise ValueError(f"Missing verified {split} trajectories: {sorted(missing)}")

    rows = {
        split: [row for task_id in sorted(expected[split]) for row in _curate_rows(selected[split][task_id])]
        for split in ("train", "dev")
    }
    output.mkdir(parents=True, exist_ok=True)
    hashes = {
        "train": _write(output / "train.jsonl", rows["train"]),
        "dev": _write(output / "test.jsonl", rows["dev"]),
    }
    counts = {}
    for split, split_rows in rows.items():
        labels = Counter(next(iter(json.loads(row["gold"]).values()))["label"].split(":", 1)[0] for row in split_rows)
        counts[split] = {
            "tasks": len(expected[split]),
            "rows": len(split_rows),
            "operation_counts": dict(sorted(labels.items())),
        }
    summary = {
        "policy": "verified successful trajectories only; calendar-grid rows excluded; at most one WAIT per task",
        "splits": counts,
        "sha256": hashes,
        "eval_split_opened": False,
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-input", type=Path, action="append", required=True)
    parser.add_argument("--dev-input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.train_input, args.dev_input, args.output), indent=2))


if __name__ == "__main__":
    main()
