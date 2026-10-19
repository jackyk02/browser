"""Remove exact content duplicates from a built CLM choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

CONTENT_FIELDS = ("state", "questions", "gold")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _unique(rows: list[dict]) -> tuple[list[dict], int]:
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for row in rows:
        key = tuple(row[field] for field in CONTENT_FIELDS)
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique, len(rows) - len(unique)


def deduplicate(source: Path, output: Path) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    unique_train, removed_train = _unique(train)
    unique_test, removed_test = _unique(test)

    train_tasks = {row["task_id"] for row in unique_train}
    test_tasks = {row["task_id"] for row in unique_test}
    if overlap := train_tasks & test_tasks:
        raise ValueError(f"Train/test task leakage: {sorted(overlap)}")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "identity": list(CONTENT_FIELDS),
        "train_rows_before": len(train),
        "train_rows_after": len(unique_train),
        "train_duplicates_removed": removed_train,
        "test_rows_before": len(test),
        "test_rows_after": len(unique_test),
        "test_duplicates_removed": removed_test,
        "train_tasks": sorted(train_tasks),
        "test_tasks": sorted(test_tasks),
        "train_sha256": _write(output / "train.jsonl", unique_train),
        "test_sha256": _write(output / "test.jsonl", unique_test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(deduplicate(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
