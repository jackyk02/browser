"""Merge exported Jev trajectories into a leakage-checked CLM choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _merge(paths: list[Path], filename: str) -> list[dict]:
    rows = [row for folder in paths for row in _read_jsonl(folder / filename)]
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        duplicates = sorted(row_id for row_id, count in Counter(ids).items() if count > 1)
        raise ValueError(f"Duplicate row ids: {duplicates}")
    return rows


def _validate(rows: list[dict], expected_split: str, task_splits: dict[str, str]) -> None:
    for row in rows:
        task_id = row["task_id"]
        actual_split = task_splits.get(task_id)
        if actual_split != expected_split:
            raise ValueError(
                f"Task {task_id!r} belongs to {actual_split!r}, expected {expected_split!r}"
            )
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])
        for question_id, answer in gold.items():
            label = str(answer["label"])
            criteria = questions.get(question_id, {}).get("criteria", {})
            if label not in criteria:
                raise ValueError(f"Gold {question_id}:{label} is absent in row {row['id']}")


def _stats(rows: list[dict], sha256: str) -> dict:
    operations = Counter(
        gold["operation"]["label"]
        for row in rows
        if "operation" in (gold := json.loads(row["gold"]))
    )
    return {
        "rows": len(rows),
        "questions": sum(len(json.loads(row["gold"])) for row in rows),
        "tasks": sorted({row["task_id"] for row in rows}),
        "operation_counts": dict(sorted(operations.items())),
        "sha256": sha256,
    }


def build(
    train_sources: list[Path],
    dev_sources: list[Path],
    tasks_path: Path,
    output: Path,
) -> dict:
    catalog = json.loads(tasks_path.read_text())["tasks"]
    task_splits = {task["id"]: task["split"] for task in catalog}
    train = _merge(train_sources, "train.jsonl")
    dev = _merge(dev_sources, "test.jsonl")
    _validate(train, "train", task_splits)
    _validate(dev, "dev", task_splits)

    train_tasks = {row["task_id"] for row in train}
    dev_tasks = {row["task_id"] for row in dev}
    overlap = train_tasks & dev_tasks
    if overlap:
        raise ValueError(f"Train/dev task leakage: {sorted(overlap)}")

    data_dir = output / "all"
    data_dir.mkdir(parents=True, exist_ok=True)
    train_hash = _write_jsonl(data_dir / "train.jsonl", train)
    dev_hash = _write_jsonl(data_dir / "test.jsonl", dev)
    manifest = {
        "format": "official-clm-typed-choice",
        "candidate_text": "exact-systemone-wire-format",
        "split_policy": "task-disjoint; labels derived from verified successful expert trajectories",
        "splits": {
            "train": _stats(train, train_hash),
            "test": _stats(dev, dev_hash),
        },
        "held_out_eval_tasks": sorted(
            task["id"] for task in catalog if task["split"] == "eval"
        ),
        "sealed_final_eval_tasks": sorted(
            task["id"] for task in catalog if task["split"] == "final_eval"
        ),
    }
    (data_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, action="append", required=True)
    parser.add_argument("--dev", type=Path, action="append", required=True)
    parser.add_argument("--tasks", type=Path, default=Path(__file__).with_name("tasks.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = build(args.train, args.dev, args.tasks, args.output)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
