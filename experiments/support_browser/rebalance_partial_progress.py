"""Add full-workflow rehearsal copies to a partial-progress support dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .app import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def build(base: Path, partial: Path, output: Path, base_copies: int = 4) -> dict:
    if base_copies < 1:
        raise ValueError("base_copies must be positive")
    base_train = _read(base / "train.jsonl")
    base_test = _read(base / "test.jsonl")
    partial_train = _read(partial / "train.jsonl")
    partial_test = _read(partial / "test.jsonl")
    if base_test != partial_test:
        raise ValueError("Partial-progress dataset changed the fixed development split")
    training_tasks = {task["id"] for task in load_tasks() if task["split"] == "train"}
    if {row["task_id"] for row in partial_train} - training_tasks:
        raise ValueError("Partial-progress data contains a non-training task")

    train = list(partial_train)
    for copy in range(2, base_copies + 1):
        train.extend({**row, "full_workflow_rehearsal_copy": copy} for row in base_train)
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "base": str(base.resolve()),
        "partial": str(partial.resolve()),
        "policy": (
            "retain all verified partial-progress rows and repeat verified full-workflow rows; "
            "copies preserve source IDs so they remain in one recipe split"
        ),
        "base_unique_rows": len(base_train),
        "base_copies": base_copies,
        "partial_dataset_rows": len(partial_train),
        "partial_only_rows": len(partial_train) - len(base_train),
        "train_rows": len(train),
        "test_rows": len(base_test),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", base_test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--partial", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-copies", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.partial, args.output, args.base_copies), indent=2))


if __name__ == "__main__":
    main()
