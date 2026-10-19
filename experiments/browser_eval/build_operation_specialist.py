"""Build a leakage-checked operation-only dataset for a dedicated CLM head."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .runner import load_tasks

QUESTION = "operation"


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def operation_row(row: dict) -> dict | None:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if QUESTION not in questions or QUESTION not in gold:
        return None
    return {
        **row,
        "questions": json.dumps({QUESTION: questions[QUESTION]}, ensure_ascii=False),
        "gold": json.dumps({QUESTION: gold[QUESTION]}, ensure_ascii=False),
        "specialist_question": QUESTION,
    }


def _counts(rows: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(
        json.loads(row["gold"])[QUESTION]["label"] for row in rows
    ).items()))


def build(base: Path, sources: list[Path], output: Path) -> dict:
    task_splits = {task["id"]: task["split"] for task in load_tasks()}
    base_train = [row for item in _read(base / "train.jsonl") if (row := operation_row(item))]
    test = [row for item in _read(base / "test.jsonl") if (row := operation_row(item))]
    for row in base_train:
        if task_splits.get(row["task_id"]) != "train":
            raise ValueError(f"Non-training base row: {row['task_id']}")
    for row in test:
        if task_splits.get(row["task_id"]) != "dev":
            raise ValueError(f"Non-development test row: {row['task_id']}")

    seen = {row["id"] for row in base_train}
    added = []
    skipped_duplicates = 0
    for source in sources:
        for item in _read(source):
            if task_splits.get(item["task_id"]) != "train":
                raise ValueError(f"Non-training supplement row: {item['task_id']}")
            row = operation_row(item)
            if row is None:
                continue
            if row["id"] in seen:
                skipped_duplicates += 1
                continue
            seen.add(row["id"])
            added.append(row)

    train = base_train + added
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "question": QUESTION,
        "base": str(base.resolve()),
        "sources": [str(path.resolve()) for path in sources],
        "base_train_rows": len(base_train),
        "added_train_rows": len(added),
        "skipped_duplicate_rows": skipped_duplicates,
        "train_rows": len(train),
        "test_rows": len(test),
        "train_operation_counts": _counts(train),
        "test_operation_counts": _counts(test),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
