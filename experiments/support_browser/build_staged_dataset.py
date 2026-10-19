"""Combine verified staged and recovery trajectories with a fixed held-out split."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .app import load_tasks


def _read(path: Path, name: str) -> list[dict]:
    return [json.loads(line) for line in (path / name).read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _content_key(row: dict) -> tuple[str, str, str]:
    return row["state"], row["questions"], row["gold"]


def _operation(row: dict) -> str:
    return json.loads(row["gold"])["operation"]["label"]


def _selected_description(row: dict) -> str:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    operation = gold["operation"]["label"]
    target = gold.get(operation.lower() + "_target", {}).get("label")
    if target is None:
        return ""
    criterion = questions[operation.lower() + "_target"]["criteria"][target]
    return criterion.get("element", "")


def build(
    train_sources: list[Path],
    dev_source: Path,
    output: Path,
    route_select_copies: int = 4,
    route_recovery_copies: int = 3,
) -> dict:
    if route_select_copies < 1 or route_recovery_copies < 1:
        raise ValueError("copy counts must be positive")
    tasks = load_tasks()
    train_task_ids = {task["id"] for task in tasks if task["split"] == "train"}
    dev_task_ids = {task["id"] for task in tasks if task["split"] == "dev"}
    test = _read(dev_source, "test.jsonl")
    if {row["task_id"] for row in test} - dev_task_ids:
        raise ValueError("Development dataset contains a non-development task")

    train = []
    seen = set()
    source_counts = []
    for source in train_sources:
        added = 0
        for row in _read(source, "train.jsonl"):
            if row["task_id"] not in train_task_ids:
                raise ValueError(f"Training dataset contains {row['task_id']}")
            key = _content_key(row)
            if key in seen:
                continue
            seen.add(key)
            train.append({**row, "staged_source": str(source.resolve())})
            added += 1
        source_counts.append({"source": str(source.resolve()), "unique_rows": added})

    route_select = [
        row for row in train
        if _operation(row) == "SELECT" and "Resolution route" in _selected_description(row)
    ]
    route_recovery = [
        row for row in train
        if _operation(row) == "CLICK" and "Change resolution route" in _selected_description(row)
    ]
    weighted = list(train)
    for rows, copies, stage in (
        (route_select, route_select_copies, "route_select"),
        (route_recovery, route_recovery_copies, "route_recovery"),
    ):
        for copy in range(2, copies + 1):
            weighted.extend({**row, "weighted_stage": stage, "stage_copy": copy} for row in rows)

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "use only end-to-end verified staged trajectories; deduplicate exact state/question/gold "
            "rows; weight route selection and wrong-route recovery while retaining row IDs"
        ),
        "sources": source_counts,
        "dev_source": str(dev_source.resolve()),
        "unique_train_rows": len(train),
        "weighted_train_rows": len(weighted),
        "test_rows": len(test),
        "route_select_rows": len(route_select),
        "route_select_copies": route_select_copies,
        "route_recovery_rows": len(route_recovery),
        "route_recovery_copies": route_recovery_copies,
        "operation_counts": dict(sorted(Counter(_operation(row) for row in weighted).items())),
        "train_sha256": _write(output / "train.jsonl", weighted),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-source", type=Path, action="append", required=True)
    parser.add_argument("--dev-source", type=Path, required=True)
    parser.add_argument("--route-select-copies", type=int, default=4)
    parser.add_argument("--route-recovery-copies", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(
        args.train_source,
        args.dev_source,
        args.output,
        args.route_select_copies,
        args.route_recovery_copies,
    ), indent=2))


if __name__ == "__main__":
    main()
