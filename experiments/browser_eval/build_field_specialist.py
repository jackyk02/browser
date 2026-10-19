"""Build task-disjoint folds for a goal-conditioned flight-field specialist."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .build_airport_specialist import _task_folds
from .goal_conditioned_targets import condition_row
from .runner import load_tasks

QUESTION = "type_text_target"
FIELD_PREFIXES = ("Where from?", "Where to?")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _field_label(candidate: dict) -> str:
    element = str(candidate.get("element", ""))
    return element.split("] ", 1)[-1].strip()


def field_row(row: dict, goal_conditioned: bool = True) -> dict | None:
    """Keep origin/destination target decisions with both fields offered as negatives."""
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if QUESTION not in questions or QUESTION not in gold:
        return None
    question = questions[QUESTION]
    criteria = question.get("criteria", {})
    labels = [_field_label(candidate) for candidate in criteria.values()]
    if not any(label.startswith("Where from?") for label in labels):
        return None
    if not any(label.startswith("Where to?") for label in labels):
        return None
    selected = criteria.get(str(gold[QUESTION]["label"]), {})
    if not _field_label(selected).startswith(FIELD_PREFIXES):
        return None
    if goal_conditioned:
        selected_row = condition_row(row, QUESTION)
        if selected_row is None:
            return None
    else:
        selected_row = {
            **row,
            "questions": json.dumps({QUESTION: question}, ensure_ascii=False),
            "gold": json.dumps({QUESTION: gold[QUESTION]}, ensure_ascii=False),
            "representation": "standard_candidate_v1",
        }
    return {**selected_row, "specialist_question": QUESTION}


def _unique(rows: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for row in rows:
        key = (row["state"], row["questions"], row["gold"])
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def build(
    source: Path,
    output: Path,
    folds: int = 5,
    goal_conditioned: bool = True,
) -> dict:
    task_splits = {task["id"]: task["split"] for task in load_tasks()}
    train = _unique([
        row
        for item in _read(source / "train.jsonl")
        if (row := field_row(item, goal_conditioned))
    ])
    fixed_dev = _unique([
        row
        for item in _read(source / "test.jsonl")
        if (row := field_row(item, goal_conditioned))
    ])
    if not train or not fixed_dev:
        raise ValueError("Field specialist requires non-empty train and fixed-development rows")
    for row in train:
        if task_splits.get(row["task_id"]) != "train":
            raise ValueError(f"Non-training field row: {row['task_id']}")
    for row in fixed_dev:
        if task_splits.get(row["task_id"]) != "dev":
            raise ValueError(f"Non-development field row: {row['task_id']}")

    task_ids = sorted({row["task_id"] for row in train})
    split_tasks = _task_folds(task_ids, folds)
    fold_manifests = []
    for index, dev_tasks in enumerate(split_tasks):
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
            "Origin/destination TYPE_TEXT targets from verified trajectories; cross-validation "
            "holds out complete route tasks and the fixed dev set remains external."
        ),
        "representation": (
            "goal_conditioned_candidate_v1" if goal_conditioned else "standard_candidate_v1"
        ),
        "question": QUESTION,
        "source": str(source.resolve()),
        "train_rows": len(train),
        "train_tasks": task_ids,
        "fixed_dev_rows": len(fixed_dev),
        "fixed_dev_tasks": sorted({row["task_id"] for row in fixed_dev}),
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
    parser.add_argument(
        "--standard-candidates",
        action="store_true",
        help="Keep reusable candidate texts instead of copying the goal into each candidate",
    )
    args = parser.parse_args()
    print(json.dumps(build(
        args.source,
        args.output,
        args.folds,
        goal_conditioned=not args.standard_candidates,
    ), indent=2))


if __name__ == "__main__":
    main()
