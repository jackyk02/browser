"""Upweight verified rows for an underrepresented browser operation."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def weight(source: Path, output: Path, operation: str, copies: int) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    selected = [
        row for row in train
        if json.loads(row["gold"]).get("operation", {}).get("label") == operation
    ]
    weighted = list(train)
    for copy in range(2, copies + 1):
        weighted.extend({
            **row,
            # Preserve the source row ID so all copies stay in one recipe split.
            "weighted_operation": operation,
            "operation_copy": copy,
        } for row in selected)
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "operation": operation,
        "copies": copies,
        "base_train_rows": len(train),
        "selected_unique_rows": len(selected),
        "train_rows": len(weighted),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", weighted),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--operation", default="SELECT")
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(weight(args.source, args.output, args.operation, args.copies), indent=2))


if __name__ == "__main__":
    main()
