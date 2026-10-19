"""Add target-only copies for selected text-entry field stages."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

DEFAULT_PREFIXES = ("Where from?",)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def selected_type_label(row: dict) -> str | None:
    if row.get("augmentation"):
        return None
    gold = json.loads(row["gold"])
    if "type_text_target" not in gold:
        return None
    target = str(gold["type_text_target"]["label"])
    state = json.loads(row["state"])
    element = next((item for item in state["elements"] if item["index"] == target), None)
    return element and element.get("label")


def boost(source: Path, output: Path, factor: int, prefixes: tuple[str, ...]) -> dict:
    if factor < 1:
        raise ValueError("factor must be positive")
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    source_rows = [
        row for row in train
        if (label := selected_type_label(row)) and label.startswith(prefixes)
    ]
    added = []
    for copy_index in range(factor):
        for row in source_rows:
            questions = json.loads(row["questions"])
            gold = json.loads(row["gold"])
            added.append({
                **row,
                "id": f"{row['id']}:stagetype:{copy_index}",
                "questions": json.dumps(
                    {"type_text_target": questions["type_text_target"]}, ensure_ascii=False
                ),
                "gold": json.dumps(
                    {"type_text_target": gold["type_text_target"]}, ensure_ascii=False
                ),
                "augmentation": "required_type_stage_boost",
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Text-stage boosting produced duplicate row IDs")
    counts = Counter(
        selected_type_label(row) or row.get("augmentation", "other") for row in augmented
    )
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "target-only copies for selected text-entry stages",
        "prefixes": list(prefixes),
        "factor": factor,
        "matched_source_rows": len(source_rows),
        "added_train_rows": len(added),
        "train_rows": len(augmented),
        "test_rows": len(test),
        "row_kinds": dict(sorted(counts.items())),
        "train_sha256": _write(output / "train.jsonl", augmented),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--factor", type=int, default=3)
    parser.add_argument("--prefix", action="append")
    args = parser.parse_args()
    print(json.dumps(boost(
        args.source,
        args.output,
        args.factor,
        tuple(args.prefix or DEFAULT_PREFIXES),
    ), indent=2))


if __name__ == "__main__":
    main()
