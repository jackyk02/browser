"""Mix support trajectories with the retained flight dataset for one unified CLM head."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(
    flight_data: Path,
    support_train: Path,
    support_dev: Path,
    output: Path,
    support_copies: int = 8,
) -> dict:
    if support_copies < 1:
        raise ValueError("support_copies must be positive")
    flight_train = _read(flight_data / "train.jsonl")
    flight_test = _read(flight_data / "test.jsonl")
    support_rows = _read(support_train / "train.jsonl")
    support_test = _read(support_dev / "test.jsonl")

    train = [{**row, "training_domain": "google_flights"} for row in flight_train]
    for copy in range(support_copies):
        train.extend({
            **row,
            # Keep copies under one group ID so the recipe's row-group validation
            # split cannot place identical copies in both train and validation.
            "id": f"support:{row['id']}",
            "training_domain": "customer_support_browser",
            "support_copy": copy + 1,
        } for row in support_rows)
    test = [
        *({**row, "evaluation_domain": "google_flights"} for row in flight_test),
        *({**row, "evaluation_domain": "customer_support_browser"} for row in support_test),
    ]
    flight_ids = {row["id"] for row in flight_train}
    support_ids = {f"support:{row['id']}" for row in support_rows}
    if flight_ids & support_ids:
        raise ValueError("Flight and support row groups overlap")
    train_tasks = {row["task_id"] for row in support_rows}
    dev_tasks = {row["task_id"] for row in support_test}
    if train_tasks & dev_tasks:
        raise ValueError("Support training and development tasks overlap")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "flight_data": str(flight_data.resolve()),
        "support_train": str(support_train.resolve()),
        "support_dev": str(support_dev.resolve()),
        "policy": (
            "retain every r43 flight rehearsal row, upweight only verified "
            "support trajectories, and select without exposing the held-out support scenarios"
        ),
        "support_copies": support_copies,
        "train_rows": len(train),
        "train_rows_by_domain": {
            "google_flights": len(flight_train),
            "customer_support_browser": len(support_rows) * support_copies,
        },
        "test_rows": len(test),
        "test_rows_by_domain": {
            "google_flights": len(flight_test),
            "customer_support_browser": len(support_test),
        },
        "support_train_tasks": len(train_tasks),
        "support_dev_tasks": len(dev_tasks),
        "support_operation_counts": dict(sorted(Counter(
            json.loads(row["gold"])["operation"]["label"] for row in support_rows
        ).items())),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flight-data", type=Path, required=True)
    parser.add_argument("--support-train", type=Path, required=True)
    parser.add_argument("--support-dev", type=Path, required=True)
    parser.add_argument("--support-copies", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(
        args.flight_data,
        args.support_train,
        args.support_dev,
        args.output,
        args.support_copies,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
