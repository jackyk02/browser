"""Remove volatile calendar prices from an existing stable Flights dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .stable_flight_state import normalize_price_free_calendar_body


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _loads(value):
    return json.loads(value) if isinstance(value, str) else value


def transform(row: dict) -> tuple[dict, bool, int, int]:
    body = {
        "model": "clm-browser-price-free-calendar",
        "state": _loads(row["state"]),
        "questions": _loads(row["questions"]),
    }
    before = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    normalized = normalize_price_free_calendar_body(body)
    after = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    changed = before != after
    result = {
        **row,
        "id": f"{row['id']}:price-free-calendar-v1",
        "state": json.dumps(normalized["state"], ensure_ascii=False, separators=(",", ":")),
        "questions": json.dumps(
            normalized["questions"], ensure_ascii=False, separators=(",", ":")
        ),
        "representation": "stable-flight-state-v3-price-free-calendar",
    }
    gold = _loads(result["gold"])["action"]["label"]
    if gold not in normalized["questions"]["action"]["criteria"]:
        raise ValueError(f"Gold action {gold} missing after calendar normalization: {row['id']}")
    return result, changed, len(before), len(after)


def build(source: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    hashes = {}
    task_sets = {}
    for split in ("train", "test"):
        rows = []
        tasks = set()
        before_bytes = after_bytes = 0
        for row in _read(source / "all" / f"{split}.jsonl"):
            normalized, changed, before, after = transform(row)
            rows.append(normalized)
            tasks.add(str(row.get("task_id", "")))
            counts[f"{split}_rows"] += 1
            counts[f"{split}_calendar_rows"] += int(changed)
            before_bytes += before
            after_bytes += after
        hashes[split] = _write(output / f"{split}.jsonl", rows)
        task_sets[split] = tasks
        counts[f"{split}_bytes_before"] = before_bytes
        counts[f"{split}_bytes_after"] = after_bytes
    overlap = task_sets["train"] & task_sets["test"]
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")
    manifest = {
        "source": str(source.resolve()),
        "representation": "stable-flight-state-v3-price-free-calendar",
        "policy": (
            "For dense exact-date calendar states, preserve executable candidate IDs while "
            "canonicalizing every date label to ISO form and removing route-dependent prices."
        ),
        "counts": dict(counts),
        "train_sha256": hashes["train"],
        "test_sha256": hashes["test"],
        "task_overlap": [],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
