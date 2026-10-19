"""Balance origin/destination text-target questions after click-target augmentation."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def balance(source: Path, output: Path, target_count: int) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in train:
        gold = json.loads(row["gold"])
        if row.get("augmentation") or "type_text_target" not in gold:
            continue
        target = str(gold["type_text_target"]["label"])
        state = json.loads(row["state"])
        element = next(item for item in state["elements"] if item["index"] == target)
        label = element["label"].strip()
        grouped[label].append(row)
    if any(len(rows) > target_count for rows in grouped.values()):
        raise ValueError("target_count is smaller than an observed text-target group")
    added = []
    for label, rows in sorted(grouped.items()):
        for index in range(target_count - len(rows)):
            source_row = rows[index % len(rows)]
            questions = json.loads(source_row["questions"])
            gold = json.loads(source_row["gold"])
            added.append({
                **source_row,
                "id": f"{source_row['id']}:typetarget:{index}",
                "questions": json.dumps({"type_text_target": questions["type_text_target"]}, ensure_ascii=False),
                "gold": json.dumps({"type_text_target": gold["type_text_target"]}, ensure_ascii=False),
                "augmentation": "type_target_stage_balance",
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Text-target balancing produced duplicate row IDs")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "type-target-only deterministic oversampling by field",
        "field_counts_before": dict(sorted((key, len(value)) for key, value in grouped.items())),
        "target_count": target_count,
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
    parser.add_argument("--target-count", type=int, default=52)
    args = parser.parse_args()
    print(json.dumps(balance(args.source, args.output, args.target_count), indent=2))


if __name__ == "__main__":
    main()
