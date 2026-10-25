"""Append a small focused curriculum without leaking repeated rows into validation."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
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
    grouped_ids: dict[str, list[dict]] = {}
    for row in focus:
        grouped_ids.setdefault(row["id"], []).append(row)
    for row_id, grouped in grouped_ids.items():
        if len(grouped) == 1:
            continue
        if any(row.get("counterfactual_group") != row_id for row in grouped):
            raise ValueError("Repeated focused IDs require an explicit counterfactual group")
        content = {(row["state"], row["questions"], row["gold"]) for row in grouped}
        if len(content) != len(grouped):
            raise ValueError("Counterfactual groups cannot contain duplicate rows")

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
    output_test = data / "test.jsonl"
    output_test.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base / "test.jsonl", output_test)
    manifest = {
        "policy": (
            "Append counterbalanced focused rows while preserving their IDs so "
            "identical rehearsal copies remain in one train/validation partition."
        ),
        "base_train_rows": len(train),
        "focused_unique_rows": len(focus),
        "focused_split_groups": len(grouped_ids),
        "copies_per_focused_row": copies,
        "train_rows": len(augmented),
        "test_rows": len(test),
        "task_overlap": [],
        "train_sha256": _write(data / "train.jsonl", augmented),
        "test_sha256": hashlib.sha256(output_test.read_bytes()).hexdigest(),
        "test_unchanged_from_base": True,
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
