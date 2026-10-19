"""Repeat non-counterfactual choice rows so targeted augmentation cannot erase base behavior."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def add_rehearsal(source: Path, output: Path, copies: int = 3) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    base = [row for row in train if row.get("augmentation") != "calendar_date_counterfactual"]
    added = [
        {
            **row,
            "id": f"{row['id']}:rehearsal:{copy}",
            "rehearsal_source_id": row["id"],
        }
        for copy in range(copies)
        for row in base
    ]
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Rehearsal produced duplicate row IDs")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "exact rehearsal copies of non-counterfactual successful decisions",
        "copies": copies,
        "base_rows": len(base),
        "counterfactual_rows": len(train) - len(base),
        "added_train_rows": len(added),
        "train_rows": len(augmented),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", augmented),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(add_rehearsal(args.source, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
