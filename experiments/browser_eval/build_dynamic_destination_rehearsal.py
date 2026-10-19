"""Rehearse verified destination decisions after a coded origin is selected."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from .runner import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _element(candidate: object) -> str:
    if isinstance(candidate, dict):
        return str(candidate.get("element", ""))
    return str(candidate)


def is_dynamic_destination_row(row: dict) -> bool:
    """Identify the live state where destination should follow a coded origin."""
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    target = str(gold.get("type_text_target", {}).get("label", ""))
    criteria = questions.get("type_text_target", {}).get("criteria", {})
    if not target or "Where to?" not in _element(criteria.get(target, {})):
        return False
    origin = next(
        (_element(candidate) for candidate in criteria.values()
         if "Where from?" in _element(candidate)),
        "",
    )
    return bool(re.search(r"\b[A-Z]{3}\b", origin))


def build(base: Path, sources: list[Path], output: Path, copies: int = 8) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    task_splits = {task["id"]: task["split"] for task in load_tasks()}
    train = _read(base / "train.jsonl")
    test = _read(base / "test.jsonl")
    candidates = [row for source in sources for row in _read(source / "train.jsonl")]
    selected = []
    seen = set()
    for row in candidates:
        if task_splits.get(row.get("task_id")) != "train":
            raise ValueError(f"Non-training rehearsal row: {row.get('task_id')}")
        key = (row["state"], row["questions"], row["gold"])
        if is_dynamic_destination_row(row) and key not in seen:
            seen.add(key)
            selected.append(row)

    added = []
    for row in selected:
        for replica in range(copies):
            added.append({
                **row,
                # A shared id keeps replicas together in the official id-based split.
                "id": row["id"],
                "rehearsal_replica": replica,
                "augmentation": "dynamic_destination_hard_negative_rehearsal",
                "rehearsal_source_id": row["id"],
            })
    augmented = train + added
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "base": str(base.resolve()),
        "sources": [str(source.resolve()) for source in sources],
        "policy": (
            "repeat only destination-after-origin decisions from successful training "
            "trajectories whose origin label includes an airport code; the already-filled "
            "origin is retained as a semantically similar incorrect candidate"
        ),
        "copies": copies,
        "base_train_rows": len(train),
        "source_rows": len(candidates),
        "selected_unique_rows": len(selected),
        "selected_tasks": sorted({row["task_id"] for row in selected}),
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
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.source, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
