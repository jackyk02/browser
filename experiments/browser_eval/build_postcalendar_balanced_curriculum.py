"""Build the balanced post-calendar recovery curriculum used for unified r132."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _unique(rows: list[dict]) -> list[dict]:
    selected = []
    seen = set()
    for row in rows:
        key = (row["state"], row["questions"], row["gold"])
        if key in seen:
            continue
        seen.add(key)
        selected.append(row)
    return selected


def _copies(rows: list[dict], label: str, count: int) -> list[dict]:
    return [
        {**row, "id": f"{row['id']}:{label}-{copy_index}"}
        for row in rows
        for copy_index in range(count)
    ]


def build(
    base: Path,
    search_rows: Path,
    destination_rows: Path,
    output: Path,
    copies: int = 4,
) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")

    base_train = _read(base / "train.jsonl")
    base_test = _read(base / "test.jsonl")
    search = _unique(_read(search_rows))
    destination = _unique(_read(destination_rows))
    if len(search) != len(destination):
        raise ValueError(
            "Search rows and destination anchors must be balanced one for one"
        )

    train = (
        base_train
        + _copies(search, "search-copy", copies)
        + _copies(destination, "destination-anchor", copies)
    )
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in base_test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    data_dir = output / "all"
    manifest = {
        "policy": (
            "Rehearse verified post-calendar Search decisions and an equal number of "
            "incomplete-destination decisions with the complete general-policy corpus."
        ),
        "base": str(base.resolve()),
        "search_source": str(search_rows.resolve()),
        "destination_source": str(destination_rows.resolve()),
        "copies": copies,
        "base_train_rows": len(base_train),
        "search_rows": len(search),
        "destination_anchor_rows": len(destination),
        "train_rows": len(train),
        "test_rows": len(base_test),
        "task_overlap": [],
        "train_sha256": _write(data_dir / "train.jsonl", train),
        "test_sha256": _write(data_dir / "test.jsonl", base_test),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--search-rows", type=Path, required=True)
    parser.add_argument("--destination-rows", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.search_rows,
        args.destination_rows,
        args.output,
        args.copies,
    ), indent=2))


if __name__ == "__main__":
    main()
