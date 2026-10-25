"""Add verified joint-action rows to a stable CLM dataset without changing its holdout."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

from .build_stable_joint_dataset import transform


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _operation_counts(rows: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(
        json.loads(row["gold"])["action"]["label"].split(":", 1)[0]
        for row in rows
    ).items()))


def build(base: Path, incremental: Path, output: Path) -> dict:
    base_train = _read(base / "all/train.jsonl")
    base_test_path = base / "all/test.jsonl"
    base_test = _read(base_test_path)
    incremental_source = _read(incremental / "train.jsonl")
    incremental_rows = [
        transformed
        for row in incremental_source
        for transformed in transform(row, balance_destination=True)
    ]

    existing_ids = {row["id"] for row in base_train}
    duplicates = [row["id"] for row in incremental_rows if row["id"] in existing_ids]
    if duplicates:
        raise ValueError(f"Incremental rows duplicate base IDs: {sorted(set(duplicates))}")

    train = base_train + incremental_rows
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in base_test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    data_dir = output / "all"
    data_dir.mkdir(parents=True, exist_ok=True)
    train_sha = _write(data_dir / "train.jsonl", train)
    # The fixed holdout is an experimental artifact, so preserve its bytes as
    # well as its rows. Re-serializing parsed JSON can change whitespace and
    # make an unchanged holdout look different from its source.
    output_test_path = data_dir / "test.jsonl"
    shutil.copyfile(base_test_path, output_test_path)
    test_sha = hashlib.sha256(output_test_path.read_bytes()).hexdigest()
    source_test_sha = hashlib.sha256(base_test_path.read_bytes()).hexdigest()
    if test_sha != source_test_sha:
        raise ValueError("Held-out test rows changed while building incremental dataset")

    manifest = {
        "representation": "stable-flight-state-v2",
        "base": str(base),
        "incremental_source": str(incremental),
        "policy": (
            "Append only decisions executed in independently verified successful training trajectories. "
            "Normalize them with the same stable state transform as the base. The fixed held-out "
            "test file is copied byte-for-byte. All live candidate actions remain in each row, so "
            "semantically close alternatives act as observed hard negatives under InfoNCE."
        ),
        "base_train_rows": len(base_train),
        "incremental_source_rows": len(incremental_source),
        "incremental_rows_after_training_augmentation": len(incremental_rows),
        "train_rows": len(train),
        "test_rows": len(base_test),
        "incremental_tasks": sorted({row["task_id"] for row in incremental_rows}),
        "incremental_operations": _operation_counts(incremental_rows),
        "train_operations": _operation_counts(train),
        "test_operations": _operation_counts(base_test),
        "train_sha256": train_sha,
        "test_sha256": test_sha,
        "test_unchanged_from_base": True,
    }
    (data_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--incremental", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.incremental, args.output), indent=2))


if __name__ == "__main__":
    main()
