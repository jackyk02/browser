"""Normalize r63 data and balance valid empty-origin/destination stages."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

from .stable_flight_state import normalize_joint_body


def _loads(value):
    return json.loads(value) if isinstance(value, str) else copy.deepcopy(value)


def _gold_label(row: dict) -> str:
    return _loads(row["gold"])["action"]["label"]


def _body(row: dict) -> dict:
    return {
        "model": "clm-browser-stable-state",
        "state": _loads(row["state"]),
        "questions": _loads(row["questions"]),
    }


def _row(row: dict, body: dict, suffix: str) -> dict:
    result = copy.deepcopy(row)
    result["id"] = f"{row['id']}:{suffix}"
    result["state"] = json.dumps(body["state"], separators=(",", ":"))
    result["questions"] = json.dumps(body["questions"], separators=(",", ":"))
    result["representation"] = "stable-flight-state-v2"
    return result


def _clear_origin(body: dict) -> bool:
    changed = False
    for element in body["state"].get("elements", []):
        if str(element.get("label", "")).strip().startswith("Where from"):
            changed = bool(element.get("value"))
            element["value"] = ""
    return changed


def transform(row: dict, *, balance_destination: bool = False) -> list[dict]:
    gold = _gold_label(row)
    original = _body(row)
    body = normalize_joint_body(original, {gold})
    rows = [_row(row, body, "stable")]
    gold_text = str(body["questions"]["action"]["criteria"].get(gold, "")).casefold()
    if gold.startswith("TYPE_TEXT:") and "where from" in gold_text:
        empty = copy.deepcopy(original)
        if _clear_origin(empty):
            empty = normalize_joint_body(empty, {gold})
            rows.append(_row(row, empty, "stable-empty-origin"))
    elif balance_destination and gold.startswith("TYPE_TEXT:") and "where to" in gold_text:
        # Empty-origin augmentation creates two origin rows for every destination
        # row. Give the destination stage equal training weight without changing
        # the held-out set or inventing a new label.
        rows.append(_row(row, body, "stable-destination-balance"))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    counts = Counter()
    for split in ("train", "test"):
        source = args.source / "all" / f"{split}.jsonl"
        output = args.output / "all" / f"{split}.jsonl"
        output.parent.mkdir(parents=True, exist_ok=True)
        written = []
        for line in source.read_text().splitlines():
            if not line.strip():
                continue
            transformed = transform(json.loads(line), balance_destination=split == "train")
            written.extend(transformed)
            counts[f"{split}_source"] += 1
            counts[f"{split}_rows"] += len(transformed)
            suffixes = [str(item["id"]).rsplit(":", 1)[-1] for item in transformed]
            counts[f"{split}_empty_origin"] += suffixes.count("stable-empty-origin")
            counts[f"{split}_destination_balance"] += suffixes.count(
                "stable-destination-balance"
            )
        output.write_text("".join(json.dumps(row) + "\n" for row in written))

    manifest = {
        "representation": "stable-flight-state-v2",
        "source": str(args.source),
        "counts": dict(counts),
        "train_sha256": hashlib.sha256((args.output / "all/train.jsonl").read_bytes()).hexdigest(),
        "test_sha256": hashlib.sha256((args.output / "all/test.jsonl").read_bytes()).hexdigest(),
        "notes": [
            "Core browser harness unchanged.",
            "Global navigation, promotional controls, and discovery tabs removed.",
            "Raw page text replaced by a deterministic summary of retained interactive elements.",
            "Search pages retain only a deterministic visible-results status derived from raw page text.",
            "Empty-origin counterfactuals added only when the demonstrated gold action types into origin.",
            "Training-only destination rows duplicated once to keep origin and destination stage weights equal.",
            "The held-out test rows are never duplicated or altered for class balance.",
        ],
    }
    (args.output / "all/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
