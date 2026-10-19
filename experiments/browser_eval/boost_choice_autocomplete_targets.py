"""Add target-only copies of successful autocomplete-option decisions."""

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


def is_autocomplete_target(row: dict) -> bool:
    if row.get("augmentation"):
        return False
    gold = json.loads(row["gold"])
    if "click_target" not in gold:
        return False
    target = str(gold["click_target"]["label"])
    state = json.loads(row["state"])
    element = next((item for item in state["elements"] if item["index"] == target), None)
    return bool(
        element
        and element.get("role") == "option"
        and element.get("label") not in {"Round trip", "One way", "Multi-city"}
    )


def boost(source: Path, output: Path, factor: int) -> dict:
    if factor < 1:
        raise ValueError("factor must be positive")
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    source_rows = [row for row in train if is_autocomplete_target(row)]
    added = []
    for copy_index in range(factor):
        for row in source_rows:
            questions = json.loads(row["questions"])
            gold = json.loads(row["gold"])
            added.append({
                **row,
                "id": f"{row['id']}:autocomplete:{copy_index}",
                "questions": json.dumps(
                    {"click_target": questions["click_target"]}, ensure_ascii=False
                ),
                "gold": json.dumps({"click_target": gold["click_target"]}, ensure_ascii=False),
                "augmentation": "autocomplete_target_boost",
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Autocomplete boosting produced duplicate row IDs")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "click-target-only copies of successful autocomplete choices",
        "factor": factor,
        "matched_source_rows": len(source_rows),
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
    parser.add_argument("--factor", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(boost(args.source, args.output, args.factor), indent=2))


if __name__ == "__main__":
    main()
