"""Merge verified full trajectories and focused hard negatives into one CLM dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .build_airport_specialist import _task_folds
from .runner import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _tag(rows: list[dict], source: str) -> list[dict]:
    return [
        {
            **row,
            "id": f"{row['id']}:unified:{source}",
            "unified_source": source,
        }
        for row in rows
    ]


def _question_counts(rows: list[dict]) -> dict[str, int]:
    counts = Counter()
    for row in rows:
        counts.update(json.loads(row["gold"]).keys())
    return dict(sorted(counts.items()))


def _source_counts(rows: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(row["unified_source"] for row in rows).items()))


def _content_duplicate_count(rows: list[dict]) -> int:
    keys = [(row["state"], row["questions"], row["gold"]) for row in rows]
    return len(keys) - len(set(keys))


def _unique_content(rows: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for row in rows:
        key = (row["state"], row["questions"], row["gold"])
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def _operation_rehearsal(
    rows: list[dict],
    operations: set[str],
    copies: int,
) -> list[dict]:
    selected = []
    for row in rows:
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])
        answer = gold.get("operation")
        if not answer or str(answer["label"]) not in operations:
            continue
        for copy in range(copies):
            selected.append({
                **row,
                "id": f"{row['id']}:unified:rare-operation-rehearsal:{copy}",
                "questions": json.dumps(
                    {"operation": questions["operation"]}, ensure_ascii=False,
                ),
                "gold": json.dumps({"operation": answer}, ensure_ascii=False),
                "unified_source": "rare_operation_rehearsal",
            })
    return selected


def build(
    base: Path,
    airport_hardneg: Path,
    field: Path,
    workflow: Path,
    output: Path,
    folds: int = 5,
    workflow_question: str | None = None,
    rare_operation_copies: int = 0,
) -> dict:
    """Build a unified head while retaining focused rows as intentional weights."""
    task_splits = {task["id"]: task["split"] for task in load_tasks()}
    sources = {
        "base_full": base,
        "airport_hard_negative": airport_hardneg,
        "field_rehearsal": field,
        "workflow_rehearsal": workflow,
    }
    train = []
    fixed_dev = []
    for name, folder in sources.items():
        train_rows = _read(folder / "train.jsonl")
        dev_rows = _read(folder / "test.jsonl")
        if name == "workflow_rehearsal" and workflow_question:
            train_rows = [
                row for row in train_rows
                if row.get("specialist_question") == workflow_question
            ]
            dev_rows = [
                row for row in dev_rows
                if row.get("specialist_question") == workflow_question
            ]
        train.extend(_tag(train_rows, name))
        fixed_dev.extend(_tag(dev_rows, name))
    if rare_operation_copies:
        train.extend(_operation_rehearsal(
            _read(base / "train.jsonl"),
            {"WAIT", "DONE"},
            rare_operation_copies,
        ))
    fixed_dev = _unique_content(fixed_dev)

    for row in train:
        if task_splits.get(row["task_id"]) != "train":
            raise ValueError(f"Non-training unified row: {row['task_id']}")
    for row in fixed_dev:
        if task_splits.get(row["task_id"]) != "dev":
            raise ValueError(f"Non-development unified row: {row['task_id']}")

    task_ids = sorted({row["task_id"] for row in train})
    fold_manifests = []
    for index, dev_tasks in enumerate(_task_folds(task_ids, folds)):
        fold_train = [row for row in train if row["task_id"] not in dev_tasks]
        fold_test = [
            row for row in train
            if row["task_id"] in dev_tasks
            and row["unified_source"] != "rare_operation_rehearsal"
        ]
        folder = output / f"fold-{index}" / "all"
        folder.mkdir(parents=True, exist_ok=True)
        fold_manifests.append({
            "fold": index,
            "train_tasks": sorted({row["task_id"] for row in fold_train}),
            "dev_tasks": sorted(dev_tasks),
            "train_rows": len(fold_train),
            "dev_rows": len(fold_test),
            "train_source_counts": _source_counts(fold_train),
            "dev_source_counts": _source_counts(fold_test),
            "train_sha256": _write(folder / "train.jsonl", fold_train),
            "test_sha256": _write(folder / "test.jsonl", fold_test),
        })

    fit_all = output / "fit-all" / "all"
    fit_all.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "One unified CLM head: complete verified successful decisions plus focused "
            "airport hard negatives and field/workflow rehearsal rows. Failed trajectories "
            "and sealed evaluation tasks are excluded. Repeated content is intentional weighting."
        ),
        "representation": "standard_candidate_v1",
        "workflow_question_filter": workflow_question,
        "rare_operation_rehearsal_copies": rare_operation_copies,
        "sources": {name: str(path.resolve()) for name, path in sources.items()},
        "train_rows": len(train),
        "train_tasks": task_ids,
        "train_source_counts": _source_counts(train),
        "train_question_counts": _question_counts(train),
        "train_intentional_content_duplicates": _content_duplicate_count(train),
        "fixed_dev_rows": len(fixed_dev),
        "fixed_dev_tasks": sorted({row["task_id"] for row in fixed_dev}),
        "fixed_dev_source_counts": _source_counts(fixed_dev),
        "fixed_dev_question_counts": _question_counts(fixed_dev),
        "fixed_dev_content_duplicates": _content_duplicate_count(fixed_dev),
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
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--airport-hardneg", type=Path, required=True)
    parser.add_argument("--field", type=Path, required=True)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--workflow-question", choices=("operation", "click_target"))
    parser.add_argument("--rare-operation-copies", type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.airport_hardneg,
        args.field,
        args.workflow,
        args.output,
        args.folds,
        args.workflow_question,
        args.rare_operation_copies,
    ), indent=2))


if __name__ == "__main__":
    main()
