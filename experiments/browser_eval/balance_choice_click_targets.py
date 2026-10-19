"""Balance semantic click-target stages with target-only expert-row copies."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

DATE_RE = re.compile(
    r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), .+ \d{4}(?:\s*,.*)?$"
)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def target_label(row: dict) -> str | None:
    gold = json.loads(row["gold"])
    if row.get("augmentation") or "click_target" not in gold:
        return None
    target = str(gold["click_target"]["label"])
    state = json.loads(row["state"])
    element = next((item for item in state["elements"] if item["index"] == target), None)
    return element and element.get("label")


def stage(label: str) -> str:
    if label == "Change ticket type. Round trip":
        return "ticket_type"
    if label == "One way":
        return "one_way"
    if label == "Departure":
        return "departure"
    if label == "Next":
        return "calendar_next"
    if label == "Search":
        return "search"
    if label.startswith("Done. Search"):
        return "calendar_done"
    if DATE_RE.match(label):
        return "calendar_day"
    return "location_suggestion"


def balance(
    source: Path,
    output: Path,
    target_count: int | None = None,
    selected_stages: set[str] | None = None,
) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in train:
        label = target_label(row)
        if label:
            grouped[stage(label)].append(row)
    observed_max = max(map(len, grouped.values()))
    target_count = observed_max if target_count is None else target_count
    if target_count < 1:
        raise ValueError("target_count must be positive")
    added = []
    for stage_name, rows in sorted(grouped.items()):
        if selected_stages and stage_name not in selected_stages:
            continue
        for index in range(max(0, target_count - len(rows))):
            source_row = rows[index % len(rows)]
            questions = json.loads(source_row["questions"])
            gold = json.loads(source_row["gold"])
            added.append({
                **source_row,
                "id": f"{source_row['id']}:targetbal:{stage_name}:{index}",
                "questions": json.dumps({"click_target": questions["click_target"]}, ensure_ascii=False),
                "gold": json.dumps({"click_target": gold["click_target"]}, ensure_ascii=False),
                "augmentation": "click_target_stage_balance",
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Click-target balancing produced duplicate row IDs")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "click-target-only deterministic oversampling by semantic stage",
        "stage_counts_before": dict(sorted((key, len(value)) for key, value in grouped.items())),
        "selected_stages": sorted(selected_stages) if selected_stages else "all",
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
    parser.add_argument("--target-count", type=int)
    parser.add_argument("--stage", action="append")
    args = parser.parse_args()
    print(json.dumps(balance(
        args.source,
        args.output,
        args.target_count,
        set(args.stage) if args.stage else None,
    ), indent=2))


if __name__ == "__main__":
    main()
