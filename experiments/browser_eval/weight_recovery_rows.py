"""Add auditable rehearsal weight to verified expert recovery rows."""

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


def build(base: Path, recovery: Path, output: Path, copies: int) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    train = _read(base / "train.jsonl")
    test = _read(base / "test.jsonl")
    recovery_rows = _read(recovery / "train.jsonl")
    added = [
        {
            **row,
            # Preserve the group ID so every replica stays on the same side of
            # the trainer's ID-based train/validation split.
            "recovery_replica": replica,
            "augmentation": "verified_expert_recovery_rehearsal",
            "recovery_source_id": row["id"],
        }
        for replica in range(copies)
        for row in recovery_rows
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "base": str(base.resolve()),
        "recovery": str(recovery.resolve()),
        "policy": "Repeat every executed row from verified successful expert recovery trajectories.",
        "copies_per_recovery_row": copies,
        "base_train_rows": len(train),
        "recovery_source_rows": len(recovery_rows),
        "added_train_rows": len(added),
        "train_rows": len(train) + len(added),
        "test_rows": len(test),
        "recovery_task_ids": sorted({row["task_id"] for row in recovery_rows}),
        "train_sha256": _write(output / "train.jsonl", train + added),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.recovery, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
