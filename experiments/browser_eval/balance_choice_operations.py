"""Balance operation labels with operation-only copies of successful expert rows."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def balance(source: Path, output: Path, target_count: int | None = None) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in train:
        operation = json.loads(row["gold"])["operation"]["label"]
        grouped[operation].append(row)
    observed_max = max(map(len, grouped.values()))
    target_count = observed_max if target_count is None else target_count
    if target_count < 1 or target_count > observed_max:
        raise ValueError(f"target_count must be between 1 and {observed_max}")
    added = []
    for operation, rows in sorted(grouped.items()):
        for index in range(max(0, target_count - len(rows))):
            source_row = rows[index % len(rows)]
            questions = json.loads(source_row["questions"])
            gold = json.loads(source_row["gold"])
            added.append({
                **source_row,
                "id": f"{source_row['id']}:opbal:{index}",
                "questions": json.dumps({"operation": questions["operation"]}, ensure_ascii=False),
                "gold": json.dumps({"operation": gold["operation"]}, ensure_ascii=False),
                "augmentation": "operation_class_balance",
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Operation balancing produced duplicate row IDs")
    after = Counter(json.loads(row["gold"])["operation"]["label"] for row in augmented)

    output.mkdir(parents=True, exist_ok=True)
    train_hash = _write(output / "train.jsonl", augmented)
    test_hash = _write(output / "test.jsonl", test)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "operation-only deterministic oversampling",
        "target_count": target_count,
        "original_train_rows": len(train),
        "added_train_rows": len(added),
        "train_rows": len(augmented),
        "test_rows": len(test),
        "operation_counts_before": dict(sorted((key, len(value)) for key, value in grouped.items())),
        "operation_counts_after": dict(sorted(after.items())),
        "train_sha256": train_hash,
        "test_sha256": test_hash,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--target-count", type=int)
    args = parser.parse_args()
    print(json.dumps(balance(args.source, args.output, args.target_count), indent=2))


if __name__ == "__main__":
    main()
