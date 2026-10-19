"""Build task-disjoint folds for a goal-conditioned airport target specialist."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from .goal_conditioned_targets import condition_row
from .runner import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _is_airport_target(row: dict) -> bool:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    label = str(gold.get("click_target", {}).get("label", ""))
    candidate = questions.get("click_target", {}).get("criteria", {}).get(label, {})
    return bool(re.search(r"\([A-Z]{3}\)", candidate.get("element", "")))


def _task_folds(task_ids: list[str], folds: int) -> list[set[str]]:
    if folds < 2:
        raise ValueError("At least two folds are required")
    groups = [set() for _ in range(folds)]
    for index, task_id in enumerate(sorted(task_ids)):
        groups[index % folds].add(task_id)
    return groups


def build(sources: list[Path], output: Path, folds: int = 3) -> dict:
    train_ids = {task["id"] for task in load_tasks() if task["split"] == "train"}
    raw = [row for source in sources for row in _read(source)]
    rows = []
    for row in raw:
        if row["task_id"] not in train_ids:
            raise ValueError(f"Non-training task in airport specialist data: {row['task_id']}")
        if not _is_airport_target(row):
            raise ValueError(f"Row is not an airport target: {row['id']}")
        conditioned = condition_row(row)
        if conditioned is None:
            raise ValueError(f"Missing click-target question: {row['id']}")
        rows.append(conditioned)
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Airport specialist row IDs must be unique")

    task_ids = sorted({row["task_id"] for row in rows})
    split_tasks = _task_folds(task_ids, folds)
    fold_manifests = []
    for index, dev_tasks in enumerate(split_tasks):
        train = [row for row in rows if row["task_id"] not in dev_tasks]
        dev = [row for row in rows if row["task_id"] in dev_tasks]
        folder = output / f"fold-{index}" / "all"
        folder.mkdir(parents=True, exist_ok=True)
        fold_manifests.append({
            "fold": index,
            "train_tasks": sorted({row["task_id"] for row in train}),
            "dev_tasks": sorted(dev_tasks),
            "train_rows": len(train),
            "dev_rows": len(dev),
            "train_sha256": _write(folder / "train.jsonl", train),
            "test_sha256": _write(folder / "test.jsonl", dev),
        })
    fit_all = output / "fit-all" / "all"
    fit_all.mkdir(parents=True, exist_ok=True)
    fit_all_manifest = {
        "train_rows": len(rows),
        "monitor_rows": len(rows),
        "selection_policy": (
            "Training epoch is fixed from cross-validation; duplicated monitor rows are not "
            "used to select or report generalization."
        ),
        "train_sha256": _write(fit_all / "train.jsonl", rows),
        "test_sha256": _write(fit_all / "test.jsonl", rows),
    }
    manifest = {
        "policy": (
            "Goal-conditioned airport-option targets from verified train trajectories; "
            "each fold holds out complete route tasks."
        ),
        "sources": [str(path.resolve()) for path in sources],
        "rows": len(rows),
        "tasks": task_ids,
        "folds": fold_manifests,
        "fit_all": fit_all_manifest,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--folds", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.folds), indent=2))


if __name__ == "__main__":
    main()
