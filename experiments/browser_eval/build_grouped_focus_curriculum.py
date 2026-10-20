"""Append a small focused curriculum without leaking repeated rows into validation."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(base: Path, focus_rows: Path, output: Path, copies: int = 8) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    train = _read(base / "train.jsonl")
    test = _read(base / "test.jsonl")
    focus = _read(focus_rows)
    if len({row["id"] for row in focus}) != len(focus):
        raise ValueError("Focused rows must have unique IDs")

    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in test}
    focus_tasks = {row["task_id"] for row in focus}
    overlap = (train_tasks | focus_tasks) & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    # Repeats intentionally share an ID. The official choice trainer splits by
    # ID, so identical rows remain together instead of leaking across train/val.
    augmented = train + [dict(row) for row in focus for _ in range(copies)]
    data = output / "all"
    manifest = {
        "policy": (
            "Append counterbalanced focused rows while preserving their IDs so "
            "identical rehearsal copies remain in one train/validation partition."
        ),
        "base_train_rows": len(train),
        "focused_unique_rows": len(focus),
        "copies_per_focused_row": copies,
        "train_rows": len(augmented),
        "test_rows": len(test),
        "task_overlap": [],
        "train_sha256": _write(data / "train.jsonl", augmented),
        "test_sha256": _write(data / "test.jsonl", test),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--focus-rows", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.focus_rows, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
