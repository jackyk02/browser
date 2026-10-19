"""Merge verified training supplements into a retained CLM choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .runner import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _content_key(row: dict) -> tuple[str, str, str]:
    return row["state"], row["questions"], row["gold"]


def merge(base: Path, supplements: list[Path], output: Path) -> dict:
    train_task_ids = {task["id"] for task in load_tasks() if task["split"] == "train"}
    base_train = _read(base / "train.jsonl")
    test = _read(base / "test.jsonl")
    merged = list(base_train)
    seen = {_content_key(row) for row in merged}
    additions = []
    for source_index, source in enumerate(supplements):
        added = 0
        for row in _read(source / "train.jsonl"):
            if row.get("task_id") not in train_task_ids:
                raise ValueError(f"Non-training supplement row: {row.get('task_id')}")
            key = _content_key(row)
            if key in seen:
                continue
            seen.add(key)
            merged.append({
                **row,
                "id": f"{row['id']}:supplement:{source_index}",
                "supplement_source": str(source.resolve()),
            })
            added += 1
        additions.append({"source": str(source.resolve()), "novel_rows": added})
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "base": str(base.resolve()),
        "policy": (
            "retain the base training set and add content-unique rows only from verified "
            "training-task supplements; preserve the original fixed development set"
        ),
        "base_train_rows": len(base_train),
        "supplements": additions,
        "added_train_rows": len(merged) - len(base_train),
        "train_rows": len(merged),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", merged),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--supplement", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(merge(args.base, args.supplement, args.output), indent=2))


if __name__ == "__main__":
    main()
