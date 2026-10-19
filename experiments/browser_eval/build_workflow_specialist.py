"""Build route-disjoint data for the main Google Flights form workflow."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .build_airport_specialist import _task_folds
from .runner import load_tasks

CLICK_PREFIXES = (
    "Change ticket type.",
    "One way",
    "Open Departure",
    "Search",
)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _label(candidate) -> str:
    if isinstance(candidate, str):
        return candidate
    return str(candidate.get("element", "")).split("] ", 1)[-1].strip()


def workflow_rows(row: dict) -> list[dict]:
    """Return operation/target examples only for verified main-form stages."""
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    operation = gold.get("operation", {}).get("label")
    stage = None
    if operation == "CLICK" and "click_target" in gold:
        target = str(gold["click_target"]["label"])
        label = _label(questions["click_target"]["criteria"].get(target, {}))
        stage = next((prefix for prefix in CLICK_PREFIXES if label.startswith(prefix)), None)
    elif operation == "TYPE_TEXT" and "type_text_target" in gold:
        target = str(gold["type_text_target"]["label"])
        label = _label(questions["type_text_target"]["criteria"].get(target, {}))
        stage = next(
            (prefix for prefix in ("Where from?", "Where to?") if label.startswith(prefix)),
            None,
        )
    if stage is None:
        return []

    selected = []
    for question_name in ("operation", "click_target"):
        if question_name == "click_target" and operation != "CLICK":
            continue
        if question_name not in questions or question_name not in gold:
            continue
        selected.append({
            **row,
            "id": f"{row['id']}:workflow:{question_name}",
            "questions": json.dumps(
                {question_name: questions[question_name]}, ensure_ascii=False,
            ),
            "gold": json.dumps({question_name: gold[question_name]}, ensure_ascii=False),
            "specialist_question": question_name,
            "workflow_stage": stage,
            "representation": "standard_candidate_v1",
        })
    return selected


def _unique(rows: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for row in rows:
        key = (row["task_id"], row["state"], row["questions"], row["gold"])
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def _counts(rows: list[dict], key: str) -> dict[str, int]:
    return dict(sorted(Counter(str(row[key]) for row in rows).items()))


def build(source: Path, output: Path, folds: int = 5) -> dict:
    task_splits = {task["id"]: task["split"] for task in load_tasks()}
    train = _unique([
        selected
        for item in _read(source / "train.jsonl")
        for selected in workflow_rows(item)
    ])
    fixed_dev = _unique([
        selected
        for item in _read(source / "test.jsonl")
        for selected in workflow_rows(item)
    ])
    if not train or not fixed_dev:
        raise ValueError("Workflow specialist requires non-empty train and development rows")
    for row in train:
        if task_splits.get(row["task_id"]) != "train":
            raise ValueError(f"Non-training workflow row: {row['task_id']}")
    for row in fixed_dev:
        if task_splits.get(row["task_id"]) != "dev":
            raise ValueError(f"Non-development workflow row: {row['task_id']}")

    task_ids = sorted({row["task_id"] for row in train})
    fold_manifests = []
    for index, dev_tasks in enumerate(_task_folds(task_ids, folds)):
        fold_train = [row for row in train if row["task_id"] not in dev_tasks]
        fold_test = [row for row in train if row["task_id"] in dev_tasks]
        folder = output / f"fold-{index}" / "all"
        folder.mkdir(parents=True, exist_ok=True)
        fold_manifests.append({
            "fold": index,
            "train_tasks": sorted({row["task_id"] for row in fold_train}),
            "dev_tasks": sorted(dev_tasks),
            "train_rows": len(fold_train),
            "dev_rows": len(fold_test),
            "train_sha256": _write(folder / "train.jsonl", fold_train),
            "test_sha256": _write(folder / "test.jsonl", fold_test),
        })

    fit_all = output / "fit-all" / "all"
    fit_all.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Only main-form operation and click-target decisions from end-to-end verified "
            "trajectories; autocomplete, calendar, result-page, and failed states are excluded."
        ),
        "representation": "standard_candidate_v1",
        "source": str(source.resolve()),
        "train_rows": len(train),
        "train_tasks": task_ids,
        "train_question_counts": _counts(train, "specialist_question"),
        "train_stage_counts": _counts(train, "workflow_stage"),
        "fixed_dev_rows": len(fixed_dev),
        "fixed_dev_tasks": sorted({row["task_id"] for row in fixed_dev}),
        "fixed_dev_question_counts": _counts(fixed_dev, "specialist_question"),
        "fixed_dev_stage_counts": _counts(fixed_dev, "workflow_stage"),
        "folds": fold_manifests,
        "fit_all": {
            "train_rows": len(train),
            "test_rows": len(fixed_dev),
            "train_sha256": _write(fit_all / "train.jsonl", train),
            "test_sha256": _write(fit_all / "test.jsonl", fixed_dev),
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.folds), indent=2))


if __name__ == "__main__":
    main()
