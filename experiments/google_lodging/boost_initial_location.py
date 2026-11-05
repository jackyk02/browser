"""Rehearse the sparse lodging-first location decision in a co-training set."""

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


def boost(source: Path, output: Path, factor: int) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    initial = [
        row
        for row in train
        if row.get("cotrain_source") == "lodging_verified_train"
        and int(row.get("step_idx", -1)) == 0
        and next(iter(json.loads(row["gold"]).values()))["label"].startswith("TYPE_TEXT:")
    ]
    # The source already contains repeated lodging exposures.  Keep one copy
    # per unique state before applying the focused factor.
    unique = {(row["state"], row["questions"]): row for row in initial}
    added = [
        {
            **row,
            "id": f"{row['id']}:initial-location:{index}",
            "augmentation": "lodging_initial_location_rehearsal",
        }
        for index in range(factor)
        for row in unique.values()
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "factor": factor,
        "unique_initial_states": len(unique),
        "added_rows": len(added),
        "train_rows": len(train) + len(added),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", train + added),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--factor", type=int, default=64)
    args = parser.parse_args()
    print(json.dumps(boost(args.source, args.output, args.factor), indent=2))


if __name__ == "__main__":
    main()
